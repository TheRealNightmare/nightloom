/** The Graph tab's AI summary panel: reading the latest summary and asking for a new one. */
import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AiProvider } from "../api/ai";
import type { AiSummary } from "../api/aiSummaries";
import { resetSchemaCache, type ApiGraph } from "../api/graph";
import { CASE_ID, makeEntity, serveCase } from "../test/caseFixtures";
import { clearCookies, FakeApi, json } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";
import { FakeSigma } from "../test/sigmaMock";
import { SUMMARY_POLL_MS } from "./summary/SummaryPanel";
import {
  SUMMARY_CANNOT_ASK,
  SUMMARY_LOCAL_ONLY,
  SUMMARY_NO_PROVIDER,
  SUMMARY_NONE,
} from "./summary/summaryText";

vi.mock("sigma", () => import("../test/sigmaMock"));

let api: FakeApi;
const path = `/cases/${CASE_ID}`;
const SUMMARIES = `${path}/ai-summaries`;
const GRAPH: ApiGraph = {
  nodes: [makeEntity("domain", "example.org")],
  edges: [],
  truncated: false,
};

function summary(overrides: Partial<AiSummary> = {}): AiSummary {
  return {
    id: "s-1",
    status: "done",
    text: "## Overview\nOne domain, example.org.\n## Notable findings\n- It resolves.",
    error: null,
    requested_by: "u-1",
    requested_by_name: "Ada Analyst",
    preset: "openai",
    preset_title: "OpenAI",
    model: "gpt-test",
    local: false,
    entities_sent: 1,
    relationships_sent: 0,
    person_skipped: 2,
    truncated: false,
    input_tokens: 300,
    output_tokens: 60,
    created_at: "2026-12-12T18:00:00Z",
    finished_at: "2026-12-12T18:00:20Z",
    ...overrides,
  };
}

function provider(overrides: Partial<AiProvider> = {}): AiProvider {
  return {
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
    ...overrides,
  };
}

let summaries: AiSummary[];
let providers: AiProvider[];

beforeEach(() => {
  api = new FakeApi().install();
  document.cookie = "nightloom_csrf=csrf-token";
  resetSchemaCache();
  summaries = [];
  providers = [provider()];
});

afterEach(() => {
  vi.useRealTimers();
  FakeSigma.reset();
  clearCookies();
});

async function openPanel(options: Parameters<typeof serveCase>[1] = {}) {
  serveCase(api, { graph: GRAPH, ...options });
  api.on("GET", SUMMARIES, () => json({ items: summaries }));
  api.on("GET", "/me/ai-providers", () => json({ items: providers }));
  renderApp(`${path}/graph`);
  const button = await screen.findByRole("button", { name: "AI summary" });
  expect(button).toHaveAttribute("aria-expanded", "false");
  await userEvent.click(button);
  expect(button).toHaveAttribute("aria-expanded", "true");
  return screen.findByRole("region", { name: "AI summary" });
}

describe("AI summary panel", () => {
  it("shows the latest summary as text, with who asked and what it rests on", async () => {
    summaries = [summary()];
    const panel = await openPanel();
    const article = await within(panel).findByRole("article", { name: "Latest summary" });
    expect(within(article).getByRole("heading", { name: "Overview", level: 3 })).toBeVisible();
    expect(within(article).getByRole("listitem")).toHaveTextContent("It resolves.");
    expect(article).toHaveTextContent("Asked for by Ada Analyst with OpenAI · gpt-test");
    expect(article).toHaveTextContent("2 person-related entities were left out.");
    expect(within(panel).getByRole("button", { name: "Summarize again" })).toBeEnabled();
    expect(panel).toHaveTextContent("nothing person-related");
  });

  it("asks with the default provider and follows the summary until it is written", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const queued = summary({ id: "s-2", status: "queued", text: null, finished_at: null });
    api.on("POST", SUMMARIES, () => json(queued, 202));
    const panel = await openPanel();
    expect(await within(panel).findByText(SUMMARY_NONE)).toBeVisible();
    expect(within(panel).getByText("With OpenAI · gpt-test")).toBeVisible();
    await userEvent.click(within(panel).getByRole("button", { name: "Summarize the case" }));
    expect(JSON.parse(api.callsTo("POST", SUMMARIES)[0]?.init.body as string)).toEqual({
      provider_id: "p-1",
    });
    expect(within(panel).getByRole("status")).toHaveTextContent(
      "Waiting to write the summary with OpenAI · gpt-test…",
    );
    expect(within(panel).getByRole("button", { name: "Summarizing…" })).toBeDisabled();
    summaries = [summary({ id: "s-2" })];
    await act(() => vi.advanceTimersByTimeAsync(SUMMARY_POLL_MS));
    expect(await within(panel).findByRole("article", { name: "Latest summary" })).toBeVisible();
    expect(within(panel).getByRole("button", { name: "Summarize again" })).toBeEnabled();
  });

  it("lets you pick one of several providers, local only when the case says so", async () => {
    providers = [
      provider(),
      provider({
        id: "p-2",
        label: "Home",
        preset: "local",
        preset_title: "Local model server",
        local: true,
        is_default: false,
        model: "llama3.2",
      }),
    ];
    api.on("POST", SUMMARIES, () => json(summary({ status: "queued" }), 202));
    const panel = await openPanel();
    const select = await within(panel).findByLabelText("AI provider");
    await userEvent.selectOptions(select, "p-2");
    await userEvent.click(within(panel).getByRole("button", { name: "Summarize the case" }));
    expect(JSON.parse(api.callsTo("POST", SUMMARIES)[0]?.init.body as string)).toEqual({
      provider_id: "p-2",
    });
  });

  it("says what to do without a provider", async () => {
    providers = [];
    const panel = await openPanel();
    expect(await within(panel).findByText(SUMMARY_NO_PROVIDER, { exact: false })).toBeVisible();
    expect(within(panel).getByRole("link", { name: "Set up an AI provider" })).toHaveAttribute(
      "href",
      "/account/ai",
    );
  });

  it("offers no cloud provider in a case limited to local models", async () => {
    const panel = await openPanel({ overrides: { ai_local_only: true } });
    expect(await within(panel).findByText(SUMMARY_LOCAL_ONLY, { exact: false })).toBeVisible();
    expect(within(panel).queryByRole("button", { name: /Summarize/ })).toBeNull();
  });

  it("shows a failure and the server's refusal", async () => {
    summaries = [
      summary({ id: "s-3", status: "failed", text: null, error: "The provider refused the key." }),
      summary(),
    ];
    api.on("POST", SUMMARIES, () =>
      json({ detail: "A summary of this case is being written." }, 409),
    );
    const panel = await openPanel();
    expect(
      await within(panel).findByText("The last summary failed: The provider refused the key."),
    ).toBeVisible();
    expect(within(panel).getByRole("article", { name: "Latest summary" })).toBeVisible();
    await userEvent.click(within(panel).getByRole("button", { name: "Summarize again" }));
    expect(await within(panel).findByRole("alert")).toHaveTextContent(
      "A summary of this case is being written.",
    );
  });

  it("lets viewers read but not ask", async () => {
    summaries = [summary()];
    const panel = await openPanel({ role: "viewer" });
    expect(await within(panel).findByRole("article", { name: "Latest summary" })).toBeVisible();
    expect(within(panel).getByText(SUMMARY_CANNOT_ASK)).toBeVisible();
    expect(within(panel).queryByRole("button", { name: /Summarize/ })).toBeNull();
    expect(api.callsTo("GET", "/me/ai-providers")).toHaveLength(0);
  });

  it("closes", async () => {
    const panel = await openPanel();
    await userEvent.click(within(panel).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("region", { name: "AI summary" })).toBeNull();
  });
});
