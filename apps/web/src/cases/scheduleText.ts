/** Words for scheduled profile runs. Pure functions, unit-tested without a DOM. */
import type { ScanSchedule, ScheduleEvery } from "../api/schedules";
import { countsSummary, keyValue } from "./changesText";

export const EVERY_LABELS: Readonly<Record<ScheduleEvery, string>> = {
  daily: "every day",
  weekly: "every week",
};

export const SCHEDULES_HINT =
  "Profile runs that repeat on their own, as if you started them: your job limits apply, they ask the sources again (no recent results), and they stop if you no longer own the case. To add one, select entities on the Graph tab, choose a profile and a repeat.";

export const REPEAT_HINT =
  "A repeated run asks the sources again every time, as if you started it, and shows what changed under Changes. Manage it under Settings.";

const PROBLEMS: Readonly<Record<string, string>> = {
  case_closed: "The case is not open, so nothing ran.",
  owner_cannot_run:
    "Whoever set it up no longer owns the case or cannot run Shuttles, so nothing ran.",
  profile_missing: "Its profile was deleted, so nothing ran.",
  nothing_to_run: "The profile has nothing to run on these entities any more.",
  too_many_jobs: "It would queue more than 100 jobs, so nothing ran.",
  run_limit: "Two runs were already in progress; it tries again within the hour.",
};

/** Why the last attempt started no run, in words (unknown codes say so plainly). */
export function problemText(problem: string): string {
  return PROBLEMS[problem] ?? "The last attempt did not start a run.";
}

/** "example.org, www.example.org and 3 more". */
export function entitiesText(keys: readonly string[], shown = 2): string {
  const names = keys.slice(0, shown).map(keyValue);
  const rest = keys.length - names.length;
  if (rest <= 0)
    return names.length === 2 ? `${names[0] ?? ""} and ${names[1] ?? ""}` : names.join(", ");
  return `${names.join(", ")} and ${String(rest)} more`;
}

/** The badge: paused, needing attention, or active. */
export function scheduleBadge(item: ScanSchedule): { status: string; label: string } {
  if (!item.enabled) return { status: "cancelled", label: "Paused" };
  if (item.last_problem !== null) return { status: "failed", label: "Needs attention" };
  if (item.last_run?.status === "running") return { status: "running", label: "Running" };
  return { status: "succeeded", label: "Active" };
}

/** What the last run did, or null before the first one. */
export function lastRunText(item: ScanSchedule): string | null {
  const run = item.last_run;
  if (run === null) return null;
  const state = run.status === "running" ? "still running" : run.status;
  return `Last run ${state}: ${countsSummary(run.changes)}.`;
}

/** The Changes tab from the day the last run started. */
export function lastRunChangesPath(caseId: string, item: ScanSchedule): string | null {
  if (item.last_run === null) return null;
  const day = item.last_run.created_at.slice(0, 10);
  return `/cases/${encodeURIComponent(caseId)}/changes?range=custom&from=${day}`;
}
