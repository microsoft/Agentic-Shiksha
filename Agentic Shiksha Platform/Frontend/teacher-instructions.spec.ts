import { expect, test, type Page } from "@playwright/test";
import type { AgentSetupDetails } from "./src/lib/api";
import type { SyncRequest } from "./src/lib/chatApi";
import {
  applyCourseFormPatch, courseFormContext, createEmptyCreateForm, undoCourseFormPatch,
} from "./src/features/create/builderTypes";

const agentId = "course-Example";
const userId = "example-teacher";
const description = "Study measurements and electrical safety.";
const original = "Always derive the measurement formula.\nGive hints before solutions.";
const edited = "Give hints before solutions.";
const savedThreadId = "saved-example-thread";
const savedMessage = { id: "saved-example-message", role: "user", content: "An existing question.", createdAt: 1 };

async function mockTeacherApp(page: Page) {
  const setup: AgentSetupDetails = {
    agentId, agentKind: "course", courseName: "Example", courseLevel: "Undergraduate",
    courseDuration: "1 Semester", additionalContext: description, teacherInstructions: original,
    prerequisites: ["__none__"], textbooks: [], knowledgeUrls: [],
    conversationStarters: [
      { title: "Learn", prompt: "Explain measurements." },
      { title: "Practice", prompt: "Give a measurement exercise." },
    ],
    sessionUuid: "00000000-0000-4000-8000-000000000001",
    agentAvatar: null,
  };
  const state = {
    setup, saves: [] as AgentSetupDetails[],
    regenerations: [] as Array<{ additionalContext?: string; teacherInstructions?: string }>,
    creations: [] as Array<{ additionalContext?: string; teacherInstructions?: string }>,
    regenerationStatus: 200,
    chatWrites: [] as string[],
  };
  await page.addInitScript(({ agentId, userId, savedThreadId, savedMessage }) => {
    if (sessionStorage.getItem("teacher-instructions-seeded")) return;
    sessionStorage.setItem("teacher-instructions-seeded", "true");
    localStorage.setItem("ekalaiva.user.v1", JSON.stringify({ version: 1, state: {
      userId, displayName: "Example Teacher", email: "user@example.com",
      role: "teacher", authProvider: "microsoft", isAuthenticated: true,
    } }));
    localStorage.setItem("ekalaiva.chat.v1", JSON.stringify({ version: 2, state: {
      onboardingCompleted: true, userStatus: "active", userName: "Example",
      userCustomInstructions: "Explain one step at a time.",
      projects: { example: {
        id: "example", name: "Example", agentId, agentName: agentId, createdAt: 1, updatedAt: 1,
      } },
      threads: { [savedThreadId]: {
        id: savedThreadId, title: "Existing discussion", agentId, userId, createdAt: 1, updatedAt: 1,
        context: { projectId: "example", mode: "course", courseSlug: "Example", agentName: agentId },
      } },
      messagesByThreadId: { [savedThreadId]: [savedMessage] }, activeThreadId: savedThreadId,
    } }));
  }, { agentId, userId, savedThreadId, savedMessage });
  await page.route("**/*", async route => {
    const request = route.request();
    const url = new URL(request.url());
    const path = url.pathname;
    if (path === "/auth/me") {
      return route.fulfill({ json: { id: userId, displayName: "Example Teacher", email: "user@example.com" } });
    }
    if (path.startsWith("/api/user/")) {
      return route.fulfill({ json: { success: true, profile: {
        id: userId, role: "teacher", status: "active", onboardingCompleted: true,
        displayName: "Example Teacher", email: "user@example.com",
        customInstructions: "Explain one step at a time.",
      } } });
    }
    if (path === "/api/config") {
      return route.fulfill({ json: { default_model: "gpt-4.1", agent_model: "gpt-4.1", allowed_models: ["gpt-4.1"], version: "test" } });
    }
    if (path === "/api/azure/agents/list") {
      return route.fulfill({ json: [{ id: agentId, name: agentId, createdById: userId, model: "gpt-4.1" }] });
    }
    if (path === "/api/agents/setup/save") {
      const saved: AgentSetupDetails = request.postDataJSON();
      state.saves.push(saved);
      Object.assign(setup, saved);
      return route.fulfill({ json: { ok: true } });
    }
    if (path.startsWith("/api/agents/setup/")) return route.fulfill({ json: setup });
    if (path.endsWith("/regenerate-prompt")) {
      state.regenerations.push(request.postDataJSON());
      return route.fulfill({ status: state.regenerationStatus, json: state.regenerationStatus === 200
        ? { ok: true, description: "Example course", conversation_starters: [], instructions_length: 100 }
        : { detail: "Could not update teaching assistant." } });
    }
    if (path === "/api/agents/check-name") return route.fulfill({ json: { exists: false } });
    if (path === "/api/knowledge/drafts") {
      return route.fulfill({ json: {
        job_id: "materials-example", session_uuid: setup.sessionUuid, index_name: "example-index",
        status: "PENDING", progress: "uploading", files: [], files_uploaded: 0,
      } });
    }
    if (path === "/api/agents/create-async") {
      state.creations.push(request.postDataJSON());
      return route.fulfill({ json: {
        job_id: "materials-example", status: "COMPLETED", progress: "created", materials_status: "ready",
        result: {
          agent_id: agentId, name: agentId, description: "Example", manage_code: "ABC123",
          conversation_starters: [], index_name: "example-index", knowledge_attached: true,
          knowledge_pending: false, materials_job_id: "materials-example", materials_status: "ready",
        },
      } });
    }
    if (path === "/api/chat/sync") {
      const batch: SyncRequest = request.postDataJSON();
      const existing = batch.messages.find(message => message.id === savedMessage.id);
      if (existing) expect(existing).toMatchObject({
        id: savedMessage.id, threadId: savedThreadId, content: savedMessage.content,
      });
      return route.fulfill({ json: {
        success: true, threadsUpserted: batch.threads.length, messagesUpserted: batch.messages.length,
      } });
    }
    if (/\/api\/(?:chat|memory|learner-profile)/.test(path) && request.method() !== "GET") {
      state.chatWrites.push(path);
    }
    if (path.startsWith("/api/")) {
      return route.fulfill({ json: {
        success: true, status: "not_available", threads: [], messages: [], files: [],
        assets: [], starters: [], versions: [], total: 0, hasMore: false, progress: null,
      } });
    }
    return url.hostname === "127.0.0.1" ? route.continue() : route.abort();
  });
  return state;
}

async function openEdit(page: Page, mode: "simplistic" | "advanced") {
  await page.goto("/library");
  await page.evaluate(({ agentId, mode }) => {
    sessionStorage.setItem("editingAgentId", agentId);
    sessionStorage.setItem("editMode", mode);
  }, { agentId, mode });
  await page.goto("/edit/Example");
  await expect(page.getByPlaceholder("e.g., Data Structures & Algorithms")).toHaveValue("Example");
  await expect(page.getByRole("button", { name: "Update", exact: true })).toBeDisabled();
}

test("teacher instruction drafts are isolated and survive Companion edits and undo", () => {
  const baseline = createEmptyCreateForm();
  expect(baseline.teacherInstructions).toBe("");
  baseline.teacherInstructions = original;
  const result = applyCourseFormPatch(baseline, baseline, {
    courseNotes: description, ...{ teacherInstructions: "Unapproved replacement" },
  });
  expect(result.form.teacherInstructions).toBe(original);
  expect(undoCourseFormPatch(result.form, baseline, result.form).teacherInstructions).toBe(original);
  expect(courseFormContext(result.form)).not.toHaveProperty("teacherInstructions");
  expect(createEmptyCreateForm().teacherInstructions).toBe("");
});

test("creation keeps faculty instructions separate and retains the draft across navigation", async ({ page }) => {
  const state = await mockTeacherApp(page);
  await page.goto("/create");
  const instructions = page.getByRole("textbox", { name: "Teacher instructions", exact: false });
  await expect(instructions).toHaveValue("");
  await page.getByPlaceholder("e.g., Data Structures & Algorithms").fill("Example");
  await page.getByRole("combobox").filter({ hasText: "Select level..." }).click();
  await page.getByRole("option", { name: "Undergraduate", exact: true }).click();
  await page.getByRole("combobox").filter({ hasText: "Select duration..." }).click();
  await page.getByRole("option", { name: "1 Semester", exact: true }).click();
  await page.getByPlaceholder("Course overview, syllabus, and learning outcomes...").fill(description);
  await instructions.fill(original);
  await page.getByRole("button", { name: "Library", exact: true }).click();
  await page.getByRole("button", { name: "Create", exact: true }).first().click();
  await expect(instructions).toHaveValue(original);
  await page.getByRole("button", { name: "Create", exact: true }).last().click();
  await expect.poll(() => state.creations.length).toBe(1);
  expect(state.creations[0]).toMatchObject({ additionalContext: description, teacherInstructions: original });
  await expect(page.getByRole("dialog", { name: "Share TA" })).toBeVisible();
});

for (const mode of ["simplistic", "advanced"] as const) {
  test(`faculty edits, deletions and clearing use normal regeneration in ${mode} mode`, async ({ page }) => {
    const state = await mockTeacherApp(page);
    const starters = structuredClone(state.setup.conversationStarters);
    for (const [index, value] of [edited, "", original].entries()) {
      await openEdit(page, mode);
      const instructions = page.getByRole("textbox", { name: "Teacher instructions", exact: false });
      await expect(instructions).toHaveValue(state.setup.teacherInstructions!);
      await instructions.fill(value);
      const update = page.getByRole("button", { name: "Update", exact: true });
      await expect(update).toBeEnabled();
      expect(state.saves).toHaveLength(index);
      await update.click();
      await expect.poll(() => state.saves.length).toBe(index + 1);
      await expect(page.getByText("Agent updated successfully", { exact: true })).toBeVisible();
      expect(state.regenerations[index]).toMatchObject({ additionalContext: description, teacherInstructions: value });
      expect(state.saves[index]).toMatchObject({ additionalContext: description, teacherInstructions: value });
      expect(state.saves[index].conversationStarters).toEqual(starters);
    }
    await openEdit(page, mode);
    await expect(page.getByRole("textbox", { name: "Teacher instructions", exact: false })).toHaveValue(original);
    await expect(page.getByPlaceholder("Course overview, syllabus, and learning outcomes...")).toHaveValue(description);
    expect(state.regenerations).toHaveLength(3);
    expect(state.chatWrites).toEqual([]);
    expect(await page.evaluate(threadId =>
      JSON.parse(localStorage.getItem("ekalaiva.chat.v1")!).state.messagesByThreadId[threadId], savedThreadId))
      .toEqual([savedMessage]);
    expect(await page.evaluate(() => JSON.parse(localStorage.getItem("ekalaiva.chat.v1")!).state.userCustomInstructions))
      .toBe("Explain one step at a time.");
  });
}

test("older TA descriptions stay unchanged until faculty manually move their instructions", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const state = await mockTeacherApp(page);
  state.setup.additionalContext = `${description}\n${original}`;
  delete state.setup.teacherInstructions;
  await openEdit(page, "simplistic");
  const instructions = page.getByRole("textbox", { name: "Teacher instructions", exact: false });
  await expect(instructions).toHaveValue("");
  await expect(page.getByPlaceholder("Course overview, syllabus, and learning outcomes...")).toHaveValue(`${description}\n${original}`);
  await instructions.fill(original);
  await page.getByPlaceholder("Course overview, syllabus, and learning outcomes...").fill(description);
  await page.getByRole("button", { name: "Update", exact: true }).click();
  await expect.poll(() => state.saves.length).toBe(1);
  expect(state.saves[0]).toMatchObject({ additionalContext: description, teacherInstructions: original });
});

test("failed faculty updates retain unsaved edits and do not save success-shaped setup data", async ({ page }) => {
  const state = await mockTeacherApp(page);
  state.regenerationStatus = 503;
  await openEdit(page, "simplistic");
  const instructions = page.getByRole("textbox", { name: "Teacher instructions", exact: false });
  await instructions.fill(edited);
  await page.getByRole("button", { name: "Update", exact: true }).click();
  await expect(page.getByText(/Failed to save:.*Could not update teaching assistant/)).toBeVisible();
  expect(state.saves).toEqual([]);
  await expect(instructions).toHaveValue(edited);
  await page.mouse.move(0, 0);
  await expect(page.locator("[data-sonner-toast]")).toHaveCount(0, { timeout: 10000 });
  state.regenerationStatus = 200;
  await page.getByRole("button", { name: "Update", exact: true }).click();
  await expect.poll(() => state.saves.length).toBe(1);
  expect(state.saves[0].teacherInstructions).toBe(edited);
});
