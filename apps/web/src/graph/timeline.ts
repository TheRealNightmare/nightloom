/**
 * The timeline under the graph: entities counted by when they were first
 * seen, in calendar bins (UTC) sized so the whole case fits in at most
 * {@link MAX_BINS} bars. Choosing bars sets the "Seen between" filter to
 * their whole days, so the graph and the timeline always agree. Pure
 * functions only, unit-tested without a DOM.
 */
import type { EntityNode } from "../domain/entities";
import { seenWindow, type SeenFilter } from "./filters";

export type TimelineStep = "day" | "week" | "month" | "year";

/** At most this many bars; the step grows (day → week → month → year) to fit. */
export const MAX_BINS = 60;

export interface TimelineBin {
  /** Start of the bin, epoch milliseconds (inclusive). */
  start: number;
  /** End of the bin, epoch milliseconds (exclusive). */
  end: number;
  /** Entities first seen in the bin. */
  count: number;
  /** The bin's first and last whole day, `YYYY-MM-DD` (UTC), as the filter takes them. */
  from: string;
  to: string;
}

export interface Timeline {
  step: TimelineStep;
  bins: TimelineBin[];
  /** The largest count, at least 1. */
  peak: number;
  /** Entities with an unreadable first-seen date (not counted in any bin). */
  undated: number;
}

const DAY_MS = 24 * 3600 * 1000;
const STEPS: readonly TimelineStep[] = ["day", "week", "month", "year"];

function time(value: string): number | null {
  const parsed = Date.parse(value);
  return Number.isFinite(parsed) ? parsed : null;
}

/** The start of the bin of `step` that holds `at` (UTC; weeks start on Monday). */
export function binStart(at: number, step: TimelineStep): number {
  const date = new Date(at);
  const year = date.getUTCFullYear();
  const month = date.getUTCMonth();
  const midnight = Date.UTC(year, month, date.getUTCDate());
  switch (step) {
    case "day":
      return midnight;
    case "week":
      // getUTCDay: Sunday 0 … Saturday 6; Monday starts the week.
      return midnight - ((date.getUTCDay() + 6) % 7) * DAY_MS;
    case "month":
      return Date.UTC(year, month, 1);
    case "year":
      return Date.UTC(year, 0, 1);
  }
}

/** The start of the bin after the one starting at `start`. */
export function nextBinStart(start: number, step: TimelineStep): number {
  const date = new Date(start);
  switch (step) {
    case "day":
      return start + DAY_MS;
    case "week":
      return start + 7 * DAY_MS;
    case "month":
      return Date.UTC(date.getUTCFullYear(), date.getUTCMonth() + 1, 1);
    case "year":
      return Date.UTC(date.getUTCFullYear() + 1, 0, 1);
  }
}

function binCount(first: number, last: number, step: TimelineStep): number {
  let count = 0;
  for (let start = binStart(first, step); start <= last; start = nextBinStart(start, step)) {
    count += 1;
    if (count > MAX_BINS) break;
  }
  return count;
}

/** `YYYY-MM-DD` of an instant (UTC). */
export function isoDay(at: number): string {
  return new Date(at).toISOString().slice(0, 10);
}

/**
 * The bins from the earliest first-seen date to the latest date seen (first
 * or last), with each entity counted in the bin of its first-seen date. Empty
 * bins are kept, so gaps show. No bins when no entity has a readable date.
 */
export function buildTimeline(nodes: readonly EntityNode[]): Timeline {
  let lo = Infinity;
  let hi = -Infinity;
  let undated = 0;
  const firsts: number[] = [];
  for (const node of nodes) {
    const first = time(node.first_seen);
    if (first === null) {
      undated += 1;
      continue;
    }
    firsts.push(first);
    lo = Math.min(lo, first);
    hi = Math.max(hi, first, time(node.last_seen) ?? first);
  }
  if (firsts.length === 0) return { step: "day", bins: [], peak: 1, undated };
  const step = STEPS.find((candidate) => binCount(lo, hi, candidate) <= MAX_BINS) ?? "year";
  const bins: TimelineBin[] = [];
  for (let start = binStart(lo, step); start <= hi; start = nextBinStart(start, step)) {
    const end = nextBinStart(start, step);
    bins.push({ start, end, count: 0, from: isoDay(start), to: isoDay(end - DAY_MS) });
  }
  for (const first of firsts) {
    const start = binStart(first, step);
    const bin = bins.find((candidate) => candidate.start === start);
    if (bin) bin.count += 1;
  }
  const peak = Math.max(1, ...bins.map((bin) => bin.count));
  return { step, bins, peak, undated };
}

/** The "Seen between" range covering bins `a` to `b` (either order), whole days. */
export function rangeOfBins(bins: readonly TimelineBin[], a: number, b: number): SeenFilter {
  const first = bins[Math.max(0, Math.min(a, b))];
  const last = bins[Math.min(bins.length - 1, Math.max(a, b))];
  if (!first || !last) return { kind: "all" };
  return { kind: "range", from: first.from, to: last.to };
}

/**
 * Which bins the current "Seen between" filter covers (they overlap its
 * window); none when the filter is off.
 */
export function binsInFilter(
  bins: readonly TimelineBin[],
  seen: SeenFilter,
  now: number,
): boolean[] {
  const window = seenWindow(seen, now);
  return bins.map((bin) => {
    if (window === null || (window.from === null && window.to === null)) return false;
    if (window.from !== null && bin.end <= window.from) return false;
    if (window.to !== null && bin.start > window.to) return false;
    return true;
  });
}

/** The index of the bin holding `at`, or null outside the timeline. */
export function binIndexOf(bins: readonly TimelineBin[], at: number): number | null {
  const index = bins.findIndex((bin) => at >= bin.start && at < bin.end);
  return index === -1 ? null : index;
}

const SHORT_MONTHS = [
  "Jan",
  "Feb",
  "Mar",
  "Apr",
  "May",
  "Jun",
  "Jul",
  "Aug",
  "Sep",
  "Oct",
  "Nov",
  "Dec",
] as const;

/** A bar's axis label: "3 Nov", "Nov 2026" or "2026" (UTC). */
export function binLabel(bin: TimelineBin, step: TimelineStep): string {
  const date = new Date(bin.start);
  const month = SHORT_MONTHS[date.getUTCMonth()] ?? "";
  switch (step) {
    case "day":
    case "week":
      return `${String(date.getUTCDate())} ${month}`;
    case "month":
      return `${month} ${String(date.getUTCFullYear())}`;
    case "year":
      return String(date.getUTCFullYear());
  }
}

/** A bar's accessible name: "Week of 3 Nov 2026: 4 entities first seen". */
export function binDescription(bin: TimelineBin, step: TimelineStep): string {
  const date = new Date(bin.start);
  const month = SHORT_MONTHS[date.getUTCMonth()] ?? "";
  const day = `${String(date.getUTCDate())} ${month} ${String(date.getUTCFullYear())}`;
  const when =
    step === "day"
      ? day
      : step === "week"
        ? `Week of ${day}`
        : step === "month"
          ? `${month} ${String(date.getUTCFullYear())}`
          : String(date.getUTCFullYear());
  const what = bin.count === 1 ? "1 entity" : `${bin.count.toLocaleString("en")} entities`;
  return `${when}: ${what} first seen`;
}

/** Every how many bars an axis label fits (labels need about `labelPx` each). */
export function labelEvery(binCount: number, widthPx: number, labelPx = 56): number {
  if (binCount <= 0 || widthPx <= 0) return 1;
  return Math.max(1, Math.ceil((binCount * labelPx) / widthPx));
}
