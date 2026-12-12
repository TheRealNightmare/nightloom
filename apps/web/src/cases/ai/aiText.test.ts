import { describe, expect, it } from "vitest";

import type { AiProvider } from "../../api/ai";
import type { AiSummary } from "../../api/aiSummaries";
import {
  basisText,
  bylineText,
  proposalStatusText,
  proposalText,
  summaryBlocks,
  thinkingText,
  usableProviders,
} from "./aiText";

const SUMMARY: AiSummary = {
  id: "s-1",
  status: "done",
  text: "## Overview\nOne domain.",
  error: null,
  requested_by: "u-1",
  requested_by_name: "Ada Analyst",
  preset: "openai",
  preset_title: "OpenAI",
  model: "gpt-test",
  local: false,
  entities_sent: 1,
  relationships_sent: 2,
  person_skipped: 0,
  truncated: false,
  input_tokens: 400,
  output_tokens: 80,
  created_at: "2026-12-12T18:00:00Z",
  finished_at: "2026-12-12T18:00:20Z",
};

describe("summaryBlocks", () => {
  it("understands headings, bullets and paragraphs only", () => {
    expect(
      summaryBlocks(
        "## Overview\nA **small** case\nabout example.org.\n\n### Notable findings\n- one\n* two\n1. three\n\nEnd <b>here</b>.",
      ),
    ).toEqual([
      { kind: "heading", text: "Overview" },
      { kind: "paragraph", text: "A small case about example.org." },
      { kind: "heading", text: "Notable findings" },
      { kind: "list", items: ["one", "two", "three"] },
      // Shown as text, never as HTML.
      { kind: "paragraph", text: "End <b>here</b>." },
    ]);
  });
});

describe("summary texts", () => {
  it("says who asked, with what, and what it rests on", () => {
    expect(bylineText(SUMMARY)).toBe(
      "Asked for by Ada Analyst with OpenAI · gpt-test, Dec 12, 2026, 6:00 PM UTC.",
    );
    expect(basisText(SUMMARY)).toBe("Based on 1 entity and 2 relationships.");
    expect(basisText({ ...SUMMARY, person_skipped: 3, local: true })).toBe(
      "Based on 1 entity and 2 relationships; 3 person-related entities were left out.",
    );
    expect(bylineText({ ...SUMMARY, requested_by_name: null, local: true })).toContain(
      "a former member with OpenAI · gpt-test (on your network)",
    );
  });

  it("offers only providers with a model, and only local ones when the case says so", () => {
    const base = { model: "m", local: false } as AiProvider;
    const cloud = { ...base, id: "c" };
    const local = { ...base, id: "l", local: true };
    const noModel = { ...base, id: "n", model: null };
    expect(usableProviders([cloud, local, noModel], false).map((p) => p.id)).toEqual(["c", "l"]);
    expect(usableProviders([cloud, local, noModel], true).map((p) => p.id)).toEqual(["l"]);
  });
});

describe("agent texts", () => {
  it("names a proposal's lookup and entities briefly", () => {
    const base = { title: "DNS records", values: ["a.example.org"] };
    expect(proposalText(base)).toBe("DNS records on a.example.org");
    expect(proposalText({ ...base, values: ["a", "b"] })).toBe("DNS records on a and b");
    expect(proposalText({ ...base, values: ["a", "b", "c", "d", "e"] })).toBe(
      "DNS records on a, b, c and 2 more",
    );
    expect(proposalStatusText("proposed")).toBeNull();
    expect(proposalStatusText("dismissed")).toBe("Dismissed.");
    expect(thinkingText({ preset_title: "OpenAI", model: "gpt-test" })).toBe(
      "Thinking with OpenAI · gpt-test…",
    );
    expect(thinkingText({ preset_title: null, model: null })).toBe("Thinking…");
  });
});
