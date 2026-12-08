import asyncio
from copy import deepcopy
import hashlib
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from azure_services.persistence import cosmos_db
from backend import main
from backend.schemas.course_creation import CourseCreationRequest, CourseSpecification
from utils import course_creation, metadata_cache
from utils.prompt_unifier import combine_course_context


DESCRIPTION = "Study measurements and electrical safety."
ORIGINAL = "Always derive the measurement formula.\nGive hints before solutions."
EDITED = "Give hints before solutions."


def creation_request(**changes):
    return CourseCreationRequest(
        name="course-example", courseName="Example", sessionUuid="a" * 36,
        additionalContext=DESCRIPTION, model="ci-agent", **changes,
    )


@pytest.mark.parametrize("description,instructions,expected", [
    (None, "", ""),
    (DESCRIPTION, "", DESCRIPTION),
    (DESCRIPTION, " \n ", DESCRIPTION),
    (None, EDITED, f"## Teacher Instructions\n\n{EDITED}"),
    (DESCRIPTION, EDITED, f"{DESCRIPTION}\n\n## Teacher Instructions\n\n{EDITED}"),
])
def test_context_composition_preserves_description_only_behavior(description, instructions, expected):
    assert combine_course_context(description, instructions) == expected


def test_creation_round_trip_and_digest_keep_separate_sources_and_legacy_jobs():
    legacy = creation_request()
    old_digest = hashlib.sha256(
        legacy.model_dump_json(exclude={"teacherInstructions"}).encode()
    ).hexdigest()
    assert course_creation.request_digest(legacy) == old_digest
    request = creation_request(teacherInstructions=ORIGINAL)
    restored = CourseCreationRequest.model_validate_json(request.model_dump_json())
    assert restored.additionalContext == DESCRIPTION
    assert restored.teacherInstructions == ORIGINAL
    assert course_creation.request_digest(restored) != old_digest
    assert course_creation.request_digest(restored) == course_creation.request_digest(request)


@pytest.mark.parametrize("value", [None, 42, "a" * 10001])
def test_creation_rejects_invalid_faculty_text(value):
    with pytest.raises(ValidationError):
        creation_request(teacherInstructions=value)


def test_specification_uses_the_combined_brief_without_changing_saved_sources(monkeypatch):
    request = creation_request(teacherInstructions=ORIGINAL)
    inference = Mock()
    inference.responses.create.return_value = SimpleNamespace(
        status="completed",
        output_text=CourseSpecification(
            description="Example", instructions="Course-specific measurement configuration."
        ).model_dump_json(),
    )
    client = MagicMock()
    client.get_openai_client.return_value.with_options.return_value.__enter__.return_value = inference
    monkeypatch.setattr(course_creation, "get_creation_client", lambda: client)
    monkeypatch.setattr(main, "redact_pii_for_model", lambda text: text)

    course_creation.generate_specification(request)

    sent = inference.responses.create.call_args.kwargs
    brief = json.loads(sent["input"].partition("Course brief:\n")[2])
    assert brief["description"] == combine_course_context(DESCRIPTION, ORIGINAL)
    assert request.additionalContext == DESCRIPTION
    assert request.teacherInstructions == ORIGINAL


def test_creation_unifies_current_faculty_text_with_existing_tools_and_model(monkeypatch):
    from azure_services.agents import agent_creation

    request = creation_request(teacherInstructions=EDITED)
    job = SimpleNamespace(
        id="job-example", session_uuid=request.sessionUuid,
        creation=SimpleNamespace(
            request=request, agent_create_started=False, memory_store_name="example-memory",
            specification=SimpleNamespace(instructions="Course-specific measurements."),
        ),
    )
    tools = [Mock()]
    builder = Mock()
    builder.build.return_value = tools
    client = Mock()
    client.agents.create_version.return_value = SimpleNamespace(version="2")
    monkeypatch.setattr(agent_creation, "AgentToolBuilder", lambda **_kwargs: builder)
    monkeypatch.setattr(course_creation, "find_owned_agent", lambda _job: None)
    monkeypatch.setattr(course_creation.material_jobs, "save_checkpoint", lambda saved: saved)
    monkeypatch.setattr(course_creation, "get_creation_client", lambda: client)

    assert course_creation.create_foundry_agent(job) == "2"
    definition = client.agents.create_version.call_args.kwargs["definition"]
    assert DESCRIPTION in definition.instructions
    assert EDITED in definition.instructions
    assert definition.instructions.count("## Teacher Instructions") == 1
    assert definition.model == request.model
    assert builder.build.call_args.kwargs["memory_scope"] == "{{$userId}}"
    assert request.additionalContext == DESCRIPTION


def test_durable_creation_saves_raw_fields_separately_and_can_resume(monkeypatch):
    request = creation_request(teacherInstructions=ORIGINAL)
    job = SimpleNamespace(
        id="job-example", owner_id="example-teacher", session_uuid=request.sessionUuid,
        creation=SimpleNamespace(
            request=request, specification=SimpleNamespace(description="Example"),
            manage_code="ABC123",
        ),
    )
    blob = Mock()
    client = Mock()
    client.get_blob_client.return_value = blob
    create_metadata = Mock()
    monkeypatch.setattr(course_creation.material_jobs.course_materials, "load_course", lambda _name: None)
    monkeypatch.setattr(cosmos_db, "_get_blob_service_client", lambda: client)
    monkeypatch.setattr(cosmos_db, "create_agent_metadata", create_metadata)
    monkeypatch.setattr(metadata_cache, "invalidate_agent_metadata", Mock())
    monkeypatch.setattr(course_creation, "enqueue_curriculum", Mock())

    for _attempt in range(2):
        course_creation.persist_created_course(job)
        saved = json.loads(blob.upload_blob.call_args.args[0])
        assert saved["additionalContext"] == DESCRIPTION
        assert saved["teacherInstructions"] == ORIGINAL
        assert create_metadata.call_args.kwargs["additional_context"] == DESCRIPTION
        assert create_metadata.call_args.kwargs["metadata"]["teacherInstructions"] == ORIGINAL


@pytest.mark.parametrize("change,expected", [
    ({}, ORIGINAL),
    ({"teacherInstructions": EDITED}, EDITED),
    ({"teacherInstructions": ""}, ""),
])
def test_setup_saves_preserve_omission_and_explicitly_clear(monkeypatch, change, expected):
    saved = Mock()
    update = Mock(return_value={"id": "course-example"})
    monkeypatch.setattr(main, "_load_setup_json", lambda _name: {
        "additionalContext": DESCRIPTION, "teacherInstructions": ORIGINAL,
    })
    monkeypatch.setattr(main, "_save_setup_json", saved)
    monkeypatch.setattr(main, "update_agent_metadata", update)
    monkeypatch.setattr(main, "_invalidate_agent_list_caches", Mock())
    details = main.AgentSetupDetails(
        agentId="course-example", agentKind="course", courseName="Example",
        courseLevel="Undergraduate", courseDuration="1 Semester",
        additionalContext=DESCRIPTION, **change,
    )

    assert main.save_agent_setup_endpoint(details) == {"ok": True}
    assert saved.call_args.args[1]["additionalContext"] == DESCRIPTION
    assert saved.call_args.args[1]["teacherInstructions"] == expected
    if change:
        assert update.call_args.kwargs["metadata"] == {"teacherInstructions": expected}
    else:
        update.assert_not_called()


@pytest.mark.parametrize("stored,expected", [
    ({}, ORIGINAL),
    ({"teacherInstructions": ""}, ""),
    ({"teacherInstructions": EDITED}, EDITED),
])
def test_setup_backfill_never_replaces_an_explicit_clear(monkeypatch, stored, expected):
    monkeypatch.setattr(cosmos_db, "load_agent_setup", lambda _name: {
        "additionalContext": DESCRIPTION, **stored,
    })
    monkeypatch.setattr(cosmos_db, "get_agent_metadata", lambda _name: {
        "metadata": {"teacherInstructions": ORIGINAL},
    })
    result = main._load_setup_json("course-example")
    assert result["teacherInstructions"] == expected
    assert result["additionalContext"] == DESCRIPTION


def test_setup_reconstruction_recovers_separate_instruction_metadata(monkeypatch, tmp_path):
    monkeypatch.setattr(cosmos_db, "load_agent_setup", lambda _name: None)
    monkeypatch.setattr(main, "_agent_setup_dir", lambda _name: tmp_path)
    monkeypatch.setattr(cosmos_db, "get_agent_metadata", lambda _name: {
        "courseName": "Example", "additionalContext": DESCRIPTION,
        "metadata": {"teacherInstructions": EDITED},
    })
    save = Mock()
    monkeypatch.setattr(cosmos_db, "save_agent_setup", save)
    result = main._load_setup_json("course-example")
    assert result["teacherInstructions"] == EDITED
    assert result["additionalContext"] == DESCRIPTION
    save.assert_called_once_with("course-example", result)


@pytest.fixture
def regeneration(monkeypatch):
    setup = {
        "additionalContext": DESCRIPTION, "teacherInstructions": ORIGINAL,
        "sessionUuid": "existing-material-session",
    }

    async def generate(**kwargs):
        return "Example", f"Course-specific configuration:\n{kwargs['course_description']}", []

    generator = AsyncMock(side_effect=generate)
    client = Mock()
    client.get_agent.return_value = SimpleNamespace(model="ci-agent")
    save = Mock(side_effect=lambda _name, data: setup.update(deepcopy(data)))
    monkeypatch.setattr(main, "call_meta_agent_for_prompt", generator)
    monkeypatch.setattr(main, "agents_client", lambda: client)
    monkeypatch.setattr(main, "_load_setup_json", lambda _name: deepcopy(setup))
    monkeypatch.setattr(main, "_save_setup_json", save)
    monkeypatch.setattr(main, "update_agent_metadata", Mock(return_value={"id": "course-example"}))
    monkeypatch.setattr(metadata_cache, "invalidate_agent_metadata", Mock())
    monkeypatch.setattr(main, "get_general_agent", Mock(side_effect=AssertionError("Do not touch student chats")))
    monkeypatch.setattr(main, "create_memory_store_for_agent", Mock(side_effect=AssertionError("Do not reset memory")))
    return setup, generator, client, save


def test_regeneration_replaces_edited_deleted_and_cleared_faculty_rules(regeneration):
    setup, generator, client, save = regeneration
    for text in [ORIGINAL, EDITED, "", ORIGINAL]:
        result = asyncio.run(main.regenerate_agent_prompt("course-example", {
            "courseName": "Example", "additionalContext": DESCRIPTION,
            "teacherInstructions": text,
        }))
        assert result["ok"] is True
        assert generator.call_args.kwargs["course_description"] == combine_course_context(DESCRIPTION, text)
        sent = client.update_agent.call_args.kwargs
        assert sent["agent_id"] == "course-example"
        assert sent["model"] == "ci-agent"
        if text:
            assert text in sent["instructions"]
        else:
            assert "## Teacher Instructions" not in sent["instructions"]
        if text in {EDITED, ""}:
            assert "Always derive the measurement formula." not in sent["instructions"]
        assert setup["additionalContext"] == DESCRIPTION
        assert setup["teacherInstructions"] == text
        assert setup["sessionUuid"] == "existing-material-session"
        assert save.call_args.args[1]["additionalContext"] == DESCRIPTION
    main.get_general_agent.assert_not_called()
    main.create_memory_store_for_agent.assert_not_called()


def test_older_regeneration_clients_keep_current_faculty_instructions(regeneration):
    setup, generator, client, _save = regeneration
    asyncio.run(main.regenerate_agent_prompt("course-example", {
        "courseName": "Example", "additionalContext": DESCRIPTION,
    }))
    assert generator.call_args.kwargs["course_description"] == combine_course_context(DESCRIPTION, ORIGINAL)
    assert ORIGINAL in client.update_agent.call_args.kwargs["instructions"]
    assert setup["teacherInstructions"] == ORIGINAL


@pytest.mark.parametrize("value", [None, 42, "a" * 10001])
def test_invalid_regeneration_input_is_rejected_before_updating(regeneration, value):
    _setup, generator, client, _save = regeneration
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.regenerate_agent_prompt("course-example", {
            "courseName": "Example", "additionalContext": DESCRIPTION,
            "teacherInstructions": value,
        }))
    assert error.value.status_code == 422
    generator.assert_not_called()
    client.update_agent.assert_not_called()


def test_curriculum_retry_keeps_existing_combined_context_semantics():
    course = {
        "id": "course-example", "courseName": "Example", "additionalContext": DESCRIPTION,
        "metadata": {"teacherInstructions": ORIGINAL},
    }
    setup = {"additionalContext": DESCRIPTION, "teacherInstructions": EDITED}
    inputs = course_creation.curriculum_inputs(course, setup)
    assert inputs.additional_context == combine_course_context(DESCRIPTION, EDITED)
    setup["teacherInstructions"] = ""
    assert course_creation.curriculum_inputs(course, setup).additional_context == DESCRIPTION


@pytest.mark.parametrize("saved_inputs", [False, True])
def test_curriculum_accepts_full_description_and_teacher_instruction_limits(monkeypatch, saved_inputs):
    request = CourseCreationRequest(
        name="course-example", courseName="Example", sessionUuid="a" * 36,
        additionalContext="d" * 160000, teacherInstructions="i" * 10000,
    )
    expected = combine_course_context(request.additionalContext, request.teacherInstructions)
    source = SimpleNamespace(
        owner_id="example-teacher",
        creation=SimpleNamespace(status="COMPLETED", request=request),
    )
    research = SimpleNamespace(
        agent_name=request.name, owner_id=source.owner_id, mode="full",
        source_job_id="job-example",
        inputs=course_creation.curriculum_inputs({}, request.model_dump()) if saved_inputs else None,
    )
    generate = Mock()
    monkeypatch.setattr(course_creation, "curriculum_is_complete", Mock(side_effect=[False, True]))
    monkeypatch.setattr(course_creation.material_jobs, "load_job", Mock(return_value=source))
    monkeypatch.setattr(main, "_background_textbook_research", generate)

    course_creation.run_curriculum_research(research)

    assert generate.call_args.kwargs["additional_context"] == expected
