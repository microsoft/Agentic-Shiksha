import importlib
from unittest.mock import MagicMock, Mock

import pytest
from azure.core.exceptions import ClientAuthenticationError


@pytest.mark.parametrize("fallback", [False, True])
def test_cosmos_credentials_use_configured_timeout(monkeypatch, fallback):
    from admin_backend.integrations import cosmos_queries as queries

    monkeypatch.setenv("AZURE_CLI_TIMEOUT", "137")
    default = Mock()
    cli = Mock()
    if fallback:
        default.return_value.get_token.side_effect = ClientAuthenticationError("Offline test")
    monkeypatch.setattr(queries, "DefaultAzureCredential", default)
    monkeypatch.setattr(queries, "AzureCliCredential", cli)
    monkeypatch.setattr(queries, "CosmosClient", Mock())
    for name in (
        "_client", "_database", "_users_container", "_agents_container",
        "_groundedness_container", "_messages_container", "_threads_container",
        "_invited_users_container", "_feedback_container", "_learning_states_container",
    ):
        monkeypatch.setattr(queries, name, None)

    queries._init()

    default.assert_called_once_with(process_timeout=137)
    if fallback:
        cli.assert_called_once_with(process_timeout=137)
    else:
        cli.assert_not_called()


@pytest.mark.parametrize("module_name,factory", [
    ("logging_agent_chat", "_get_credential"),
    ("token_stats", "_get_client"),
    ("groundedness_evaluator", "_get_credential"),
])
def test_integration_credentials_use_configured_timeout(monkeypatch, module_name, factory):
    monkeypatch.setenv("AZURE_CLI_TIMEOUT", "137")
    monkeypatch.setenv("AZURE_AI_SEARCH_ENDPOINT", "https://example.search.windows.net")
    monkeypatch.setenv("COMMON_INDEX_NAME", "test-index")
    monkeypatch.setenv("AZURE_EVAL_MODEL", "test-model")
    module = importlib.import_module(f"admin_backend.integrations.{module_name}")
    credential = Mock()
    monkeypatch.setattr(module, "DefaultAzureCredential", credential)
    if module_name == "logging_agent_chat":
        monkeypatch.setattr(module, "_credential", None)
    if module_name == "token_stats":
        monkeypatch.setattr(module, "AIProjectClient", Mock())

    getattr(module, factory)()

    credential.assert_called_once_with(process_timeout=137)


def test_evaluator_cli_fallback_uses_configured_timeout(monkeypatch):
    monkeypatch.setenv("AZURE_CLI_TIMEOUT", "137")
    monkeypatch.setenv("AZURE_AI_SEARCH_ENDPOINT", "https://example.search.windows.net")
    monkeypatch.setenv("COMMON_INDEX_NAME", "test-index")
    monkeypatch.setenv("AZURE_EVAL_MODEL", "test-model")
    from admin_backend.integrations import groundedness_evaluator as evaluator

    default = Mock()
    default.return_value.get_token.side_effect = ClientAuthenticationError("Offline test")
    cli = Mock()
    monkeypatch.setattr(evaluator, "DefaultAzureCredential", default)
    monkeypatch.setattr(evaluator, "AzureCliCredential", cli)

    evaluator._get_credential()

    default.assert_called_once_with(process_timeout=137)
    cli.assert_called_once_with(process_timeout=137)


def test_attachment_credential_uses_configured_timeout(monkeypatch):
    import azure.identity
    import azure.storage.blob
    from admin_backend.integrations.attachments import download_attachment

    monkeypatch.setenv("AZURE_CLI_TIMEOUT", "137")
    credential = MagicMock()
    monkeypatch.setattr(azure.identity, "DefaultAzureCredential", credential)
    monkeypatch.setattr(azure.storage.blob, "BlobServiceClient", MagicMock())

    download_attachment("teststorage", "test-container", "test-blob")

    credential.assert_called_once_with(process_timeout=137)
