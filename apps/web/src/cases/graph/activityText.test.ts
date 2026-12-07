import { describe, expect, it } from "vitest";

import type { ScanRun } from "../../api/scans";
import { makeJob } from "../../test/caseFixtures";
import { currentActivity, finishedText } from "./activityText";

const run = (overrides: Partial<ScanRun> = {}): ScanRun =>
  ({
    id: "r-1",
    case_id: "c-1",
    profile_id: "p-1",
    profile_name: "Quick domain recon",
    requested_by: null,
    status: "running",
    stop_reason: null,
    entities: 3,
    total: 9,
    released: 5,
    waiting: 4,
    skipped: 0,
    jobs: { queued: 1, running: 1, succeeded: 3, failed: 0, cancelled: 0 },
    use_cache: true,
    pivot: false,
    max_depth: 2,
    max_jobs: 200,
    max_entities: 500,
    discovered: 0,
    depth: 0,
    capped: null,
    created_at: "2026-12-07T10:00:00Z",
    finished_at: null,
    ...overrides,
  }) satisfies ScanRun;

const stats = (entities: number, relationships: number) => ({
  entities_created: entities,
  entities_updated: 0,
  relationships_created: relationships,
  relationships_updated: 0,
  findings_rejected: 0,
  rejected_reasons: {},
  entities_touched: [],
});

describe("currentActivity", () => {
  it("is nothing while nothing runs", () => {
    expect(
      currentActivity([makeJob({ status: "succeeded" })], [run({ status: "finished" })]),
    ).toBeNull();
  });

  it("tells a profile run first, with its progress", () => {
    const activity = currentActivity([makeJob({ status: "running" })], [run()]);
    expect(activity).toMatchObject({
      headline: "Running “Quick domain recon” on 3 entities.",
      progress: 3 / 9,
      job: null,
    });
    expect(activity?.detail).toMatch(/^3 of 9 done · 1 running · 1 queued · 4 waiting\./);
  });

  it("names one lookup, waiting or running, and offers to cancel it", () => {
    const queued = makeJob();
    expect(currentActivity([queued], [])).toMatchObject({
      headline: "Waiting to look up example.org with dns.",
      job: queued,
    });
    expect(currentActivity([makeJob({ status: "running" })], [])?.headline).toBe(
      "Looking up example.org with dns.",
    );
  });

  it("counts several lookups and names the first two", () => {
    const jobs = [
      makeJob({ id: "a", status: "running" }),
      makeJob({ id: "b", input_key: "domain:example.com" }),
      makeJob({ id: "c", shuttle_name: "crtsh", status: "running" }),
    ];
    expect(currentActivity(jobs, [])).toEqual({
      headline: "3 lookups under way: 2 running, 1 waiting.",
      detail: "dns on example.org, dns on example.com and 1 more.",
      progress: null,
      job: null,
    });
  });
});

describe("finishedText", () => {
  it("says what the lookups added", () => {
    expect(
      finishedText([
        makeJob({ status: "succeeded", stats: stats(2, 3) }),
        makeJob({ status: "succeeded", stats: stats(0, 1) }),
      ]),
    ).toBe("Done: 2 lookups added 2 entities and 4 relationships.");
  });

  it("says when nothing was new, and what failed", () => {
    expect(finishedText([makeJob({ status: "succeeded", stats: stats(0, 0) })])).toBe(
      "Done: 1 lookup found nothing new.",
    );
    expect(
      finishedText([
        makeJob({ status: "failed", stats: stats(0, 0) }),
        makeJob({ status: "cancelled", stats: stats(1, 0) }),
      ]),
    ).toBe(
      "Done: 2 lookups added 1 entity and 0 relationships. 1 failed, 1 cancelled; Details says why.",
    );
  });
});
