import { useState } from "react";
import { Link } from "react-router";

import { isActive, type Job } from "../../api/shuttles";
import type { ScanRun } from "../../api/scans";
import { currentActivity, finishedText, jobLabel } from "./activityText";
import { describeJobError } from "./jobText";

export interface ActivityBarProps {
  /** The case's jobs, newest first. */
  jobs: readonly Job[];
  runs: readonly ScanRun[];
  canCancel: boolean;
  onCancel: (jobId: string) => Promise<unknown>;
  /** Whether the Jobs panel is open, and opening or closing it. */
  jobsOpen: boolean;
  onToggleJobs: () => void;
  /** Where the case's recent changes are listed. */
  changesHref: string;
}

/**
 * The bar over a case's graph that says what is happening: what runs now,
 * how far it got, and, once everything has finished, what it found (until
 * dismissed). Hidden while nothing has run since the page opened.
 */
export function ActivityBar({
  jobs,
  runs,
  canCancel,
  onCancel,
  jobsOpen,
  onToggleJobs,
  changesHref,
}: ActivityBarProps) {
  const activity = currentActivity(jobs, runs);
  // The jobs seen under way since the bar was last cleared: their outcome is told once they end.
  const [batch, setBatch] = useState<readonly string[]>([]);
  const activeIds = jobs.filter(isActive).map((job) => job.id);
  const fresh = activeIds.filter((id) => !batch.includes(id));
  if (fresh.length > 0) {
    const stillRunning = batch.some((id) => activeIds.includes(id));
    setBatch(stillRunning ? [...batch, ...fresh] : fresh);
  }
  const [cancelling, setCancelling] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const finished =
    activity === null && batch.length > 0
      ? jobs.filter((job) => batch.includes(job.id) && !isActive(job))
      : [];
  if (activity === null && finished.length === 0) return null;

  const cancel = (job: Job) => {
    setCancelling(job.id);
    setError(null);
    onCancel(job.id).then(
      () => {
        setCancelling(null);
      },
      (caught: unknown) => {
        setCancelling(null);
        setError(describeJobError(caught));
      },
    );
  };
  const details = (
    <button
      type="button"
      className="button button--ghost button--small"
      aria-expanded={jobsOpen}
      aria-controls="case-jobs"
      onClick={onToggleJobs}
    >
      {jobsOpen ? "Hide details" : "Details"}
    </button>
  );

  if (activity === null) {
    return (
      <section className="activity activity--done" aria-label="What happened">
        <span className="activity__dot" aria-hidden="true" />
        <p className="activity__text" role="status">
          {finishedText(finished)}
        </p>
        <Link className="button button--ghost button--small" to={changesHref}>
          See what changed
        </Link>
        {details}
        <button
          type="button"
          className="button button--ghost button--small"
          onClick={() => {
            setBatch([]);
          }}
        >
          Dismiss
        </button>
      </section>
    );
  }

  const job = activity.job;
  return (
    <section className="activity" aria-label="What is happening">
      <span className="activity__dot activity__dot--busy" aria-hidden="true" />
      <p className="activity__text" role="status">
        <strong>{activity.headline}</strong>
        {activity.detail !== null && <span className="activity__detail"> {activity.detail}</span>}
      </p>
      {activity.progress !== null && (
        <progress
          className="activity__progress"
          max={1}
          value={activity.progress}
          aria-label="Progress"
        />
      )}
      {details}
      {job !== null && canCancel && (
        <button
          type="button"
          className="button button--ghost button--small"
          aria-label={`Cancel ${jobLabel(job)}`}
          disabled={cancelling === job.id || job.cancel_requested}
          onClick={() => {
            cancel(job);
          }}
        >
          {job.cancel_requested ? "Cancelling…" : "Cancel"}
        </button>
      )}
      {error !== null && (
        <span className="activity__error" role="alert">
          {error}
        </span>
      )}
    </section>
  );
}
