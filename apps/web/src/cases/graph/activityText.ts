/**
 * What the activity bar over a case's graph says: what is running now, in
 * plain words, and once everything has finished, what it found.
 */
import { isActive, type Job } from "../../api/shuttles";
import type { ScanRun } from "../../api/scans";
import { runProgressText } from "./runText";

const plural = (count: number, one: string, many: string) =>
  `${count.toLocaleString("en")} ${count === 1 ? one : many}`;

const valueOf = (key: string) => key.slice(key.indexOf(":") + 1);

/** "dns on example.org": one job, as the Jobs panel names it. */
export function jobLabel(job: Job): string {
  return `${job.shuttle_name} on ${valueOf(job.input_key)}`;
}

export interface Activity {
  /** One line on what is happening. */
  headline: string;
  /** More detail, or null. */
  detail: string | null;
  /** Share done, 0 to 1, when it can be told. */
  progress: number | null;
  /** The one job a Cancel button stops, when only one runs on its own. */
  job: Job | null;
}

/** What is running now (a profile run first), or null when nothing is. */
export function currentActivity(jobs: readonly Job[], runs: readonly ScanRun[]): Activity | null {
  const run = runs.find((candidate) => candidate.status === "running");
  if (run) {
    const { succeeded, failed, cancelled } = run.jobs;
    const done = succeeded + failed + cancelled;
    return {
      headline: `Running “${run.profile_name}” on ${plural(run.entities, "entity", "entities")}.`,
      detail: `${runProgressText(run)}. New finds appear in the graph as they arrive.`,
      progress: run.total > 0 ? Math.min(1, done / run.total) : null,
      job: null,
    };
  }
  const active = jobs.filter(isActive);
  const [first] = active;
  if (first === undefined) return null;
  if (active.length === 1) {
    return {
      headline:
        first.status === "queued"
          ? `Waiting to look up ${valueOf(first.input_key)} with ${first.shuttle_name}.`
          : `Looking up ${valueOf(first.input_key)} with ${first.shuttle_name}.`,
      detail: "New finds appear in the graph as they arrive.",
      progress: null,
      job: first,
    };
  }
  const running = active.filter((job) => job.status === "running").length;
  const named = active.slice(0, 2).map(jobLabel);
  const rest = active.length - named.length;
  return {
    headline: `${plural(active.length, "lookup", "lookups")} under way: ${String(running)} running, ${String(active.length - running)} waiting.`,
    detail: `${named.join(", ")}${rest > 0 ? ` and ${String(rest)} more` : ""}.`,
    progress: null,
    job: null,
  };
}

/** Once a batch of jobs has finished: what they added, and what failed. */
export function finishedText(jobs: readonly Job[]): string {
  const entities = jobs.reduce((sum, job) => sum + job.stats.entities_created, 0);
  const relationships = jobs.reduce((sum, job) => sum + job.stats.relationships_created, 0);
  const failed = jobs.filter((job) => job.status === "failed").length;
  const cancelled = jobs.filter((job) => job.status === "cancelled").length;
  const lookups = plural(jobs.length, "lookup", "lookups");
  const found =
    entities + relationships === 0
      ? `Done: ${lookups} found nothing new.`
      : `Done: ${lookups} added ${plural(entities, "entity", "entities")} and ${plural(relationships, "relationship", "relationships")}.`;
  const problems = [
    failed > 0 ? `${String(failed)} failed` : null,
    cancelled > 0 ? `${String(cancelled)} cancelled` : null,
  ].filter((part) => part !== null);
  return problems.length > 0 ? `${found} ${problems.join(", ")}; Details says why.` : found;
}
