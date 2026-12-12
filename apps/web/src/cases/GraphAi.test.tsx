/**
 * The Graph tab's AI panel: the case summary (reading it, asking for a new one)
 * and the agent (private conversations, proposals run only when approved).
 */
import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AgentMessage, AgentProposal, Conversation } from "../api/agent";
import type { AiProvider } from "../api/ai";
import type { AiSummary } from "../api/aiSummaries";
import { resetSchemaCache, type ApiGraph } from "../api/graph";
import { CASE_ID, makeEntity, makeJob, makeRun, serveCase } from "../test/caseFixtures";
import { clearCookies, FakeApi, json } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";
import { FakeSigma } from "../test/sigmaMock";
import { AGENT_POLL_MS } from "./ai/AgentView";
import { SUMMARY_POLL_MS } from "./ai/SummaryView";
import {
  AGENT_CANNOT_ASK,
  AGENT_EMPTY,
  SUMMARY_CANNOT_ASK,
  SUMMARY_LOCAL_ONLY,
  SUMMARY_NO_PROVIDER,
  SUMMARY_NONE,
} from "./ai/aiText";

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
  const button = await screen.findByRole("button", { name: "AI" });
  expect(button).toHaveAttribute("aria-expanded", "false");
  await userEvent.click(button);
  expect(button).toHaveAttribute("aria-expanded", "true");
  return screen.findByRole("region", { name: "AI" });
}

describe("AI panel: summary", () => {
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
    expect(screen.queryByRole("region", { name: "AI" })).toBeNull();
  });
});

// --- the agent ---------------------------------------------------------------------------

const CONVERSATIONS = `${path}/agent/conversations`;

function message(overrides: Partial<AgentMessage> = {}): AgentMessage {
  return {
    id: "m-2",
    role: "assistant",
    status: "done",
    content: "## Hosting\n- example.org has one address.",
    error: null,
    proposals: [],
    preset_title: "OpenAI",
    model: "gpt-test",
    local: false,
    entities_sent: 1,
    person_skipped: 0,
    truncated: false,
    created_at: "2026-12-12T18:00:00Z",
    finished_at: "2026-12-12T18:00:05Z",
    ...overrides,
  };
}

const QUESTION = message({
  id: "m-1",
  role: "user",
  content: "What hosts example.org?",
  preset_title: null,
  model: null,
});
const DNS_PROPOSAL: AgentProposal = {
  kind: "shuttle",
  name: "dns",
  title: "DNS records",
  entities: ["domain:example.org"],
  values: ["example.org"],
  reason: "See where it points.",
  status: "proposed",
};

function conversation(messages: AgentMessage[]): Conversation {
  return {
    id: "c-1",
    title: "What hosts example.org?",
    created_at: "2026-12-12T18:00:00Z",
    updated_at: "2026-12-12T18:00:05Z",
    messages,
  };
}

async function openAgent(
  current: Conversation | null,
  options: Parameters<typeof serveCase>[1] = {},
) {
  api.on("GET", CONVERSATIONS, () => json({ items: current === null ? [] : [current] }));
  if (current !== null) api.on("GET", `${CONVERSATIONS}/c-1`, () => json(current));
  const panel = await openPanel(options);
  await userEvent.click(within(panel).getByRole("button", { name: "Agent" }));
  return panel;
}

describe("AI panel: agent", () => {
  it("asks a question and follows the answer", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const thinking = conversation([QUESTION, message({ status: "queued", content: null })]);
    api.on("POST", CONVERSATIONS, () => json(thinking, 202));
    const panel = await openAgent(null);
    expect(await within(panel).findByText(AGENT_EMPTY)).toBeVisible();
    const form = within(panel).getByRole("form", { name: "Ask the agent" });
    await userEvent.type(within(form).getByLabelText("Your question"), "What hosts example.org?");
    await userEvent.click(within(form).getByRole("button", { name: "Ask" }));
    expect(JSON.parse(api.callsTo("POST", CONVERSATIONS)[0]?.init.body as string)).toEqual({
      question: "What hosts example.org?",
      provider_id: "p-1",
    });
    const list = within(panel).getByRole("list", { name: "Messages" });
    expect(within(list).getByText("What hosts example.org?")).toBeVisible();
    expect(within(list).getByRole("status")).toHaveTextContent("Thinking with OpenAI · gpt-test…");
    expect(within(form).getByLabelText("Your question")).toHaveValue("");
    expect(within(form).getByRole("button", { name: "Waiting for the answer…" })).toBeDisabled();
    api.on("GET", `${CONVERSATIONS}/c-1`, () => json(conversation([QUESTION, message()])));
    await act(() => vi.advanceTimersByTimeAsync(AGENT_POLL_MS));
    expect(await within(list).findByRole("heading", { name: "Hosting" })).toBeVisible();
  });

  it("runs a proposal only when approved, then marks it started", async () => {
    const answered = conversation([QUESTION, message({ proposals: [DNS_PROPOSAL] })]);
    api.on("POST", `${path}/jobs`, () => json(makeJob(), 201));
    api.on("PATCH", `${CONVERSATIONS}/c-1/messages/m-2/proposals/0`, () =>
      json(message({ proposals: [{ ...DNS_PROPOSAL, status: "started" }] })),
    );
    const panel = await openAgent(answered);
    const proposal = await within(panel).findByRole("listitem", {
      name: "DNS records on example.org",
    });
    expect(proposal).toHaveTextContent("See where it points.");
    expect(api.callsTo("POST", `${path}/jobs`)).toHaveLength(0);
    await userEvent.click(within(proposal).getByRole("button", { name: "Run" }));
    expect(JSON.parse(api.callsTo("POST", `${path}/jobs`)[0]?.init.body as string)).toEqual({
      shuttle: "dns",
      entity_key: "domain:example.org",
    });
    expect(
      JSON.parse(
        api.callsTo("PATCH", `${CONVERSATIONS}/c-1/messages/m-2/proposals/0`)[0]?.init
          .body as string,
      ),
    ).toEqual({ status: "started" });
    expect(await within(proposal).findByText(/Started: its progress shows/)).toBeVisible();
    expect(within(proposal).queryByRole("button", { name: "Run" })).toBeNull();
  });

  it("runs a profile proposal as one run on all its entities", async () => {
    const profile: AgentProposal = {
      ...DNS_PROPOSAL,
      kind: "profile",
      name: "quick-domain-recon",
      title: "Quick domain recon",
    };
    api.on("POST", `${path}/scan-runs`, () => json(makeRun(), 201));
    api.on("PATCH", `${CONVERSATIONS}/c-1/messages/m-2/proposals/0`, () =>
      json(message({ proposals: [{ ...profile, status: "started" }] })),
    );
    const panel = await openAgent(conversation([QUESTION, message({ proposals: [profile] })]));
    const proposal = await within(panel).findByRole("listitem", {
      name: "Quick domain recon on example.org",
    });
    await userEvent.click(within(proposal).getByRole("button", { name: "Run" }));
    const body = JSON.parse(
      api.callsTo("POST", `${path}/scan-runs`)[0]?.init.body as string,
    ) as Record<string, unknown>;
    expect(body["profile_id"]).toBe("quick-domain-recon");
    expect(body["entity_keys"]).toEqual(["domain:example.org"]);
  });

  it("dismisses a proposal, and shows a refused run", async () => {
    const two = [DNS_PROPOSAL, { ...DNS_PROPOSAL, name: "rdap", title: "Registration data" }];
    api.on("POST", `${path}/jobs`, () =>
      json({ detail: "You already have 10 jobs running." }, 409),
    );
    api.on("PATCH", `${CONVERSATIONS}/c-1/messages/m-2/proposals/1`, () =>
      json(message({ proposals: [DNS_PROPOSAL, { ...two[1]!, status: "dismissed" }] })),
    );
    const panel = await openAgent(conversation([QUESTION, message({ proposals: two })]));
    const first = await within(panel).findByRole("listitem", {
      name: "DNS records on example.org",
    });
    await userEvent.click(within(first).getByRole("button", { name: "Run" }));
    expect(await within(first).findByRole("alert")).toHaveTextContent("10 jobs running");
    expect(api.callsTo("PATCH", `${CONVERSATIONS}/c-1/messages/m-2/proposals/0`)).toHaveLength(0);
    const second = within(panel).getByRole("listitem", {
      name: "Registration data on example.org",
    });
    await userEvent.click(within(second).getByRole("button", { name: "Dismiss" }));
    expect(await within(second).findByText("Dismissed.")).toBeVisible();
  });

  it("opens the latest conversation, starts a new one and deletes one", async () => {
    api.on("DELETE", `${CONVERSATIONS}/c-1`, () => new Response(null, { status: 204 }));
    const panel = await openAgent(conversation([QUESTION, message()]));
    const picker = await within(panel).findByLabelText("Conversation");
    expect(picker).toHaveValue("c-1");
    await userEvent.selectOptions(picker, "");
    expect(within(panel).getByText(AGENT_EMPTY)).toBeVisible();
    await userEvent.selectOptions(picker, "c-1");
    await userEvent.click(
      await within(panel).findByRole("button", { name: "Delete this conversation" }),
    );
    expect(api.callsTo("DELETE", `${CONVERSATIONS}/c-1`)).toHaveLength(1);
    expect(await within(panel).findByText(AGENT_EMPTY)).toBeVisible();
    expect(within(panel).queryByLabelText("Conversation")).toBeNull();
  });

  it("shows a failed answer", async () => {
    const panel = await openAgent(
      conversation([
        QUESTION,
        message({ status: "failed", content: null, error: "The provider refused the key." }),
      ]),
    );
    expect(await within(panel).findByText("The provider refused the key.")).toBeVisible();
  });

  it("is for editors and owners", async () => {
    const panel = await openAgent(null, { role: "viewer" });
    expect(within(panel).getByText(AGENT_CANNOT_ASK)).toBeVisible();
    expect(api.callsTo("GET", CONVERSATIONS)).toHaveLength(0);
  });
});
