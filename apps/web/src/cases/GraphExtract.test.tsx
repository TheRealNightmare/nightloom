/** "Find entities in text": paste, review, tick, add through the ordinary entity endpoint. */
import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Extraction, Finding } from "../api/extractions";
import { resetSchemaCache, type ApiEntity, type ApiGraph } from "../api/graph";
import { MORE_STORAGE_KEY } from "../graph/preferences";
import { CASE_ID, makeEntity, serveCase } from "../test/caseFixtures";
import { clearCookies, FakeApi, json } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";
import { FakeSigma } from "../test/sigmaMock";
import { EXTRACT_POLL_MS } from "./graph/ExtractDialog";
import { aiLabel } from "./graph/extractText";

vi.mock("sigma", () => import("../test/sigmaMock"));

let api: FakeApi;
const path = `/cases/${CASE_ID}`;
const EXTRACTIONS = `${path}/extractions`;
const TEXT = "ফিশিং সাইট example[.]org, ঠিকানা 192.0.2.10। বাংলাদেশ ব্যাংক জানিয়েছে।";
const KNOWN = makeEntity("domain", "example.org");
const GRAPH: ApiGraph = { nodes: [KNOWN], edges: [], truncated: false };

function finding(overrides: Partial<Finding> = {}): Finding {
  return {
    type: "domain",
    value: "example.org",
    key: "domain:example.org",
    written: "example.org",
    context: "ফিশিং সাইট example.org, ঠিকানা 192.0.2.10।",
    source: "rules",
    english: null,
    ...overrides,
  };
}

const ADDRESS = finding({
  type: "ip_address",
  value: "192.0.2.10",
  key: "ip_address:192.0.2.10",
  written: "192.0.2.10",
});
const BANK = finding({
  type: "organization",
  value: "বাংলাদেশ ব্যাংক",
  key: "organization:বাংলাদেশ ব্যাংক",
  written: "বাংলাদেশ ব্যাংক",
  context: "বাংলাদেশ ব্যাংক জানিয়েছে।",
  source: "ai",
  english: "Bangladesh Bank",
});

function extraction(overrides: Partial<Extraction> = {}): Extraction {
  return {
    id: "x-1",
    status: "done",
    use_ai: false,
    findings: [finding(), ADDRESS],
    person_skipped: 0,
    truncated: false,
    error: null,
    preset_title: null,
    model: null,
    local: false,
    created_at: "2026-12-13T06:00:00Z",
    finished_at: "2026-12-13T06:00:00Z",
    ...overrides,
  };
}

const PROVIDER = {
  id: "p-1",
  preset: "openai",
  preset_title: "OpenAI",
  label: "OpenAI",
  base_url: "https://api.openai.com/v1",
  local: false,
  key_hint: "sk-…wxyz",
  model: "gpt-test",
  is_default: true,
  test_status: "ok",
  tested_at: null,
  test_message: null,
  models: [],
  created_at: "2026-12-12T10:00:00Z",
};

beforeEach(() => {
  api = new FakeApi().install();
  document.cookie = "nightloom_csrf=csrf-token";
  window.localStorage.setItem(MORE_STORAGE_KEY, "on");
  resetSchemaCache();
});

afterEach(() => {
  vi.useRealTimers();
  FakeSigma.reset();
  clearCookies();
  window.localStorage.clear();
});

async function openDialog(options: Parameters<typeof serveCase>[1] = {}) {
  serveCase(api, { graph: GRAPH, ...options });
  api.on("GET", "/me/ai-providers", () => json({ items: [PROVIDER] }));
  renderApp(`${path}/graph`);
  await userEvent.click(await screen.findByRole("button", { name: "Find entities in text" }));
  return screen.findByRole("dialog", { name: "Find entities in text" });
}

const bodyOf = (method: string, url: string, index = 0): unknown =>
  JSON.parse(api.callsTo(method, url)[index]?.init.body as string);

describe("Find entities in text", () => {
  it("finds, lets you untick, and adds the rest with a note quoting the text", async () => {
    api.on("POST", EXTRACTIONS, () => json(extraction(), 201));
    const added: Record<string, ApiEntity> = {
      "domain:example.org": KNOWN,
      "ip_address:192.0.2.10": makeEntity("ip_address", "192.0.2.10"),
    };
    api.on("POST", `${path}/entities`, (init) => {
      const body = JSON.parse(init.body as string) as { type: string; value: string };
      const entity = added[`${body.type}:${body.value}`];
      return json(entity, entity === KNOWN ? 200 : 201);
    });
    const dialog = await openDialog();
    await userEvent.click(within(dialog).getByLabelText("Text"));
    await userEvent.paste(TEXT);
    await userEvent.click(within(dialog).getByRole("button", { name: "Find entities" }));
    expect(bodyOf("POST", EXTRACTIONS)).toEqual({ text: TEXT, use_ai: false });
    expect(await within(dialog).findByRole("status")).toHaveTextContent(
      "Found 2: 1 domain and 1 IP address.",
    );
    const list = within(dialog).getByRole("list", { name: "Found in the text" });
    const boxes = within(list).getAllByRole("checkbox");
    expect(boxes.map((box) => (box as HTMLInputElement).checked)).toEqual([true, true]);
    await userEvent.click(within(dialog).getByRole("button", { name: "Add 2 to the case" }));
    await waitFor(() => {
      expect(api.callsTo("POST", `${path}/entities`)).toHaveLength(2);
    });
    expect(bodyOf("POST", `${path}/entities`, 1)).toEqual({
      type: "ip_address",
      value: "192.0.2.10",
      note: "Found in pasted text: “ফিশিং সাইট example.org, ঠিকানা 192.0.2.10।”",
    });
    expect(await screen.findByText(/Added 2 entities from the text; 1 was already/)).toBeVisible();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("adds only what stays ticked", async () => {
    api.on("POST", EXTRACTIONS, () => json(extraction(), 201));
    api.on("POST", `${path}/entities`, () => json(makeEntity("ip_address", "192.0.2.10"), 201));
    const dialog = await openDialog();
    await userEvent.click(within(dialog).getByLabelText("Text"));
    await userEvent.paste(TEXT);
    await userEvent.click(within(dialog).getByRole("button", { name: "Find entities" }));
    await userEvent.click(await within(dialog).findByRole("checkbox", { name: /^Domain/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Add 1 to the case" }));
    await waitFor(() => {
      expect(api.callsTo("POST", `${path}/entities`)).toHaveLength(1);
    });
    expect((bodyOf("POST", `${path}/entities`) as { value: string }).value).toBe("192.0.2.10");
  });

  it("adds names found by AI as they arrive, ticked", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const queued = extraction({
      status: "queued",
      use_ai: true,
      preset_title: "OpenAI",
      model: "gpt-test",
      finished_at: null,
    });
    api.on("POST", EXTRACTIONS, () => json(queued, 201));
    api.on("GET", `${EXTRACTIONS}/x-1`, () =>
      json(extraction({ use_ai: true, findings: [finding(), ADDRESS, BANK] })),
    );
    const dialog = await openDialog();
    await userEvent.click(within(dialog).getByLabelText("Text"));
    await userEvent.paste(TEXT);
    await userEvent.click(within(dialog).getByLabelText(aiLabel(false)));
    expect(within(dialog).getByText("With OpenAI · gpt-test")).toBeVisible();
    await userEvent.click(within(dialog).getByRole("button", { name: "Find entities" }));
    expect(bodyOf("POST", EXTRACTIONS)).toEqual({ text: TEXT, use_ai: true, provider_id: "p-1" });
    expect(await within(dialog).findByRole("status")).toHaveTextContent(
      "Finding names with OpenAI · gpt-test…",
    );
    await act(() => vi.advanceTimersByTimeAsync(EXTRACT_POLL_MS));
    const bank = await within(dialog).findByRole("checkbox", { name: /বাংলাদেশ ব্যাংক/ });
    expect(bank).toBeChecked();
    expect(within(dialog).getByText(/English: Bangladesh Bank · found by AI/)).toBeVisible();
    expect(within(dialog).getByRole("button", { name: "Add 3 to the case" })).toBeEnabled();
  });

  it("says what was left out and why the model failed", async () => {
    api.on("POST", EXTRACTIONS, () =>
      json(
        extraction({
          status: "failed",
          use_ai: true,
          error: "The provider refused the key.",
          person_skipped: 2,
        }),
        201,
      ),
    );
    const dialog = await openDialog();
    await userEvent.click(within(dialog).getByLabelText("Text"));
    await userEvent.paste(TEXT);
    await userEvent.click(within(dialog).getByRole("button", { name: "Find entities" }));
    expect(
      await within(dialog).findByText("Finding names failed: The provider refused the key."),
    ).toBeVisible();
    expect(within(dialog).getByText(/2 person-related values were left out/)).toBeVisible();
    await userEvent.click(within(dialog).getByRole("button", { name: "Back to the text" }));
    expect(within(dialog).getByLabelText("Text")).toHaveValue(TEXT);
  });

  it("starts an empty case from pasted text", async () => {
    serveCase(api, { graph: { nodes: [], edges: [], truncated: false } });
    api.on("GET", "/me/ai-providers", () => json({ items: [] }));
    renderApp(`${path}/graph`);
    await userEvent.click(await screen.findByRole("button", { name: "Paste text…" }));
    const dialog = await screen.findByRole("dialog", { name: "Find entities in text" });
    // No provider: the rules still work, the AI choice is off with a way to set one up.
    expect(within(dialog).getByLabelText(aiLabel(false))).toBeDisabled();
    expect(within(dialog).getByRole("link", { name: "Set up an AI provider" })).toBeVisible();
  });
});
