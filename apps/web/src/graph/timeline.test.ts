import { describe, expect, it } from "vitest";

import type { EntityNode } from "../domain/entities";
import {
  binDescription,
  binIndexOf,
  binLabel,
  binStart,
  binsInFilter,
  buildTimeline,
  labelEvery,
  MAX_BINS,
  rangeOfBins,
} from "./timeline";

function node(id: string, first: string, last = first): EntityNode {
  return {
    id,
    type: "domain",
    label: id,
    confidence: 0.9,
    source: "manual",
    first_seen: first,
    last_seen: last,
  };
}

const NOW = Date.parse("2026-11-30T12:00:00Z");

describe("binStart", () => {
  it("starts days at midnight, weeks on Monday, months on the 1st and years on 1 January (UTC)", () => {
    // Sunday 29 November 2026, late evening.
    const at = Date.parse("2026-11-29T23:30:00Z");
    expect(new Date(binStart(at, "day")).toISOString()).toBe("2026-11-29T00:00:00.000Z");
    expect(new Date(binStart(at, "week")).toISOString()).toBe("2026-11-23T00:00:00.000Z");
    expect(new Date(binStart(at, "month")).toISOString()).toBe("2026-11-01T00:00:00.000Z");
    expect(new Date(binStart(at, "year")).toISOString()).toBe("2026-01-01T00:00:00.000Z");
    // A Monday starts its own week.
    expect(new Date(binStart(Date.parse("2026-11-30T08:00:00Z"), "week")).toISOString()).toBe(
      "2026-11-30T00:00:00.000Z",
    );
  });
});

describe("buildTimeline", () => {
  it("counts entities by the day they were first seen, keeping empty days", () => {
    const timeline = buildTimeline([
      node("a", "2026-11-20T09:00:00Z"),
      node("b", "2026-11-20T18:00:00Z"),
      node("c", "2026-11-23T10:00:00Z", "2026-11-25T10:00:00Z"),
    ]);
    expect(timeline.step).toBe("day");
    // 20 to 25 November: the last sighting extends the timeline.
    expect(timeline.bins.map((bin) => [bin.from, bin.count])).toEqual([
      ["2026-11-20", 2],
      ["2026-11-21", 0],
      ["2026-11-22", 0],
      ["2026-11-23", 1],
      ["2026-11-24", 0],
      ["2026-11-25", 0],
    ]);
    expect(timeline.peak).toBe(2);
  });

  it("grows the step to weeks, months and years to stay within the bar limit", () => {
    const weeks = buildTimeline([
      node("a", "2026-06-01T00:00:00Z"),
      node("b", "2026-11-30T00:00:00Z"),
    ]);
    expect(weeks.step).toBe("week");
    expect(weeks.bins[0]?.from).toBe("2026-06-01");
    expect(weeks.bins[0]?.to).toBe("2026-06-07");
    const months = buildTimeline([
      node("a", "2024-02-10T00:00:00Z"),
      node("b", "2026-11-26T00:00:00Z"),
    ]);
    expect(months.step).toBe("month");
    expect(months.bins).toHaveLength(34);
    expect(months.bins[0]?.to).toBe("2024-02-29");
    const years = buildTimeline([
      node("a", "1990-05-01T00:00:00Z"),
      node("b", "2026-11-26T00:00:00Z"),
    ]);
    expect(years.step).toBe("year");
    expect(years.bins.length).toBeLessThanOrEqual(MAX_BINS);
    for (const timeline of [weeks, months, years]) {
      expect(timeline.bins.reduce((sum, bin) => sum + bin.count, 0)).toBe(2);
    }
  });

  it("leaves out entities without a readable date, and counts them", () => {
    const timeline = buildTimeline([node("a", "not a date"), node("b", "2026-11-20T09:00:00Z")]);
    expect(timeline.undated).toBe(1);
    expect(timeline.bins).toHaveLength(1);
    expect(buildTimeline([node("a", "")]).bins).toEqual([]);
    expect(buildTimeline([]).bins).toEqual([]);
  });
});

describe("choosing bars", () => {
  const { bins } = buildTimeline([
    node("a", "2026-11-20T09:00:00Z"),
    node("b", "2026-11-25T09:00:00Z"),
  ]);

  it("turns bars into a range of whole days, in either order", () => {
    expect(rangeOfBins(bins, 1, 3)).toEqual({
      kind: "range",
      from: "2026-11-21",
      to: "2026-11-23",
    });
    expect(rangeOfBins(bins, 3, 1)).toEqual({
      kind: "range",
      from: "2026-11-21",
      to: "2026-11-23",
    });
    expect(rangeOfBins([], 0, 0)).toEqual({ kind: "all" });
  });

  it("marks the bars the time filter covers", () => {
    expect(binsInFilter(bins, { kind: "all" }, NOW).some(Boolean)).toBe(false);
    expect(
      binsInFilter(bins, { kind: "range", from: "2026-11-22", to: "2026-11-23" }, NOW),
    ).toEqual([false, false, true, true, false, false]);
    // An open end covers everything on that side.
    expect(binsInFilter(bins, { kind: "range", from: "2026-11-24", to: null }, NOW)).toEqual([
      false,
      false,
      false,
      false,
      true,
      true,
    ]);
    expect(binsInFilter(bins, { kind: "range", from: null, to: null }, NOW).some(Boolean)).toBe(
      false,
    );
    // Last 7 days from 30 November: 23 November 12:00 onwards.
    expect(binsInFilter(bins, { kind: "preset", preset: "7d" }, NOW)).toEqual([
      false,
      false,
      false,
      true,
      true,
      true,
    ]);
  });

  it("finds the bar holding an instant", () => {
    expect(binIndexOf(bins, Date.parse("2026-11-22T23:59:59Z"))).toBe(2);
    expect(binIndexOf(bins, Date.parse("2026-12-01T00:00:00Z"))).toBeNull();
  });
});

describe("labels", () => {
  it("names bars for the axis and for screen readers", () => {
    const { bins, step } = buildTimeline([node("a", "2026-11-20T09:00:00Z")]);
    const bin = bins[0];
    if (!bin) throw new Error("no bin");
    expect(binLabel(bin, step)).toBe("20 Nov");
    expect(binDescription(bin, step)).toBe("20 Nov 2026: 1 entity first seen");
    expect(binDescription({ ...bin, count: 1200 }, "week")).toBe(
      "Week of 20 Nov 2026: 1,200 entities first seen",
    );
    expect(binLabel(bin, "month")).toBe("Nov 2026");
    expect(binDescription(bin, "year")).toBe("2026: 1 entity first seen");
  });

  it("labels every bar when there is room, else every few", () => {
    expect(labelEvery(10, 800)).toBe(1);
    expect(labelEvery(60, 600)).toBe(6);
    expect(labelEvery(10, 0)).toBe(1);
  });
});
