import { describe, expect, it } from "vitest";

import type { CustodyEvent, EvidenceItem } from "../api/custody";
import { bundleSelection } from "../api/custody";
import { bundleSummary, chainText, custodyText, itemName, sizeText } from "./evidenceText";

const base: CustodyEvent = {
  id: 1,
  evidence_id: "e",
  evidence_label: "a.pdf",
  occurred_at: "2026-12-13T10:00:00Z",
  action: "uploaded",
  actor_user_id: null,
  actor_name: "Ada Analyst",
  sha256: "a".repeat(64),
  details: {},
  hash: "b".repeat(64),
};
const say = (
  action: CustodyEvent["action"],
  details: Record<string, unknown> = {},
  actor = "Ada Analyst",
) => custodyText({ ...base, action, details, actor_name: actor });

describe("evidence texts", () => {
  it("tells each custody event in words", () => {
    expect(
      say("captured", { entity_key: "url:https://example.org/login" }, "system:shuttle:screenshot"),
    ).toBe("The screenshot Shuttle captured it from https://example.org/login.");
    expect(say("uploaded", { filename: "a.pdf", size: 2_500_000 })).toBe(
      "Ada Analyst uploaded it (a.pdf, 2.4 MB).",
    );
    expect(say("attached", { entity_key: "domain:example.org" })).toBe(
      "Ada Analyst attached it to example.org.",
    );
    expect(say("described", { description: "" })).toBe("Ada Analyst removed its description.");
    expect(say("verified", { matches: true })).toBe(
      "Ada Analyst checked it: the file still matches its SHA-256.",
    );
    expect(say("verified", { matches: false, problem: "missing" })).toBe(
      "Ada Analyst checked it: the file is missing from the store.",
    );
    expect(say("removed", { reason: "Wrong case." })).toBe(
      "Ada Analyst removed the file: “Wrong case.”",
    );
  });

  it("names files and sizes", () => {
    const shot = {
      kind: "screenshot",
      filename: null,
      entity_key: "url:https://example.org/",
    } as EvidenceItem;
    expect(itemName(shot)).toBe("Screenshot of https://example.org/");
    expect(sizeText(null)).toBe("size not recorded");
    expect(sizeText(900)).toBe("900 bytes");
    expect(sizeText(12_288)).toBe("12 KB");
  });

  it("says whether the chain holds", () => {
    expect(chainText({ ok: true, events: 1, first_broken_id: null })).toBe(
      "Intact: 1 event, none changed or removed.",
    );
    expect(chainText({ ok: true, events: 0, first_broken_id: null })).toBe(
      "The custody log is empty.",
    );
  });

  it("tells an export in words", () => {
    const sha = "c".repeat(64);
    expect(say("exported", { bundle_sha256: sha, included: true })).toBe(
      `Ada Analyst handed it over in an evidence bundle (SHA-256 ${sha}).`,
    );
    expect(say("exported", { bundle_sha256: sha, included: false, problem: "missing" })).toBe(
      `Ada Analyst downloaded an evidence bundle (SHA-256 ${sha}) without it: it was missing from the store.`,
    );
  });

  it("names the ticked files the shortest way", () => {
    const ids = ["a", "b", "c", "d"];
    expect(bundleSelection(ids, new Set(ids))).toEqual({});
    expect(bundleSelection(ids, new Set(["b"]))).toEqual({ item: ["b"] });
    expect(bundleSelection(ids, new Set(["a", "b", "c"]))).toEqual({ exclude: ["d"] });
    const many = Array.from({ length: 300 }, (_, i) => String(i));
    expect(bundleSelection(many, new Set(many.slice(0, 150)))).toBeNull();
    expect(bundleSelection(many, new Set(many.slice(0, 250)))).toEqual({
      exclude: many.slice(250),
    });
  });

  it("sums up a bundle", () => {
    const file = (size: number | null): EvidenceItem => ({
      id: String(size),
      kind: "upload",
      sha256: "a".repeat(64),
      filename: "a.pdf",
      content_type: "application/pdf",
      size,
      description: null,
      entity_key: null,
      added_by: null,
      added_by_name: null,
      added_at: "2026-12-13T10:00:00Z",
      removed_at: null,
      inline: false,
    });
    expect(bundleSummary([], 3)).toBe("No files chosen.");
    expect(bundleSummary([file(2048)], 1)).toBe("All 1 file, about 2 KB.");
    expect(bundleSummary([file(2048), file(null)], 3)).toBe("2 of 3 files, up to 5.0 MB.");
  });
});
