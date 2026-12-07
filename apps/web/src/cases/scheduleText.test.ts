import { describe, expect, it } from "vitest";

import { makeSchedule } from "../test/caseFixtures";
import {
  entitiesText,
  lastRunChangesPath,
  lastRunText,
  problemText,
  scheduleBadge,
} from "./scheduleText";

describe("schedule words", () => {
  it("names the entities, a few at a time", () => {
    expect(entitiesText(["domain:example.org"])).toBe("example.org");
    expect(entitiesText(["domain:example.org", "domain:example.com"])).toBe(
      "example.org and example.com",
    );
    expect(entitiesText(["domain:a.example", "domain:b.example", "domain:c.example"])).toBe(
      "a.example, b.example and 1 more",
    );
  });

  it("explains every problem, and an unknown one plainly", () => {
    for (const code of [
      "case_closed",
      "owner_cannot_run",
      "profile_missing",
      "nothing_to_run",
      "too_many_jobs",
      "run_limit",
    ]) {
      expect(problemText(code)).not.toBe("The last attempt did not start a run.");
    }
    expect(problemText("new_reason")).toBe("The last attempt did not start a run.");
  });

  it("chooses a badge and sums up the last run", () => {
    expect(scheduleBadge(makeSchedule()).label).toBe("Active");
    expect(scheduleBadge(makeSchedule({ enabled: false, last_problem: "case_closed" })).label).toBe(
      "Paused",
    );
    expect(scheduleBadge(makeSchedule({ last_problem: "case_closed" })).label).toBe(
      "Needs attention",
    );
    const running = makeSchedule({
      last_run: {
        id: "r",
        status: "running",
        created_at: "2026-12-06T23:30:00Z",
        finished_at: null,
        changes: { entity_added: 0, relationship_added: 0, property_changed: 1 },
      },
    });
    expect(scheduleBadge(running).label).toBe("Running");
    expect(lastRunText(running)).toBe(
      "Last run still running: 0 entities added · 0 relationships added · 1 property changed.",
    );
    expect(lastRunText(makeSchedule())).toBeNull();
    expect(lastRunChangesPath("c 1", running)).toBe(
      "/cases/c%201/changes?range=custom&from=2026-12-06",
    );
    expect(lastRunChangesPath("c1", makeSchedule())).toBeNull();
  });
});
