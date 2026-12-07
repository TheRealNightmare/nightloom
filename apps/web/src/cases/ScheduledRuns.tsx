import { useEffect, useId, useState } from "react";
import { Link } from "react-router";

import type { Case } from "../api/cases";
import { RequestAbortedError } from "../api/client";
import {
  deleteSchedule,
  listSchedules,
  setScheduleEnabled,
  type ScanSchedule,
} from "../api/schedules";
import { Modal } from "../components/Modal";
import { describeCaseError } from "./errors";
import { LoadError } from "./Feedback";
import { RelativeTime } from "./RelativeTime";
import {
  entitiesText,
  EVERY_LABELS,
  lastRunChangesPath,
  lastRunText,
  problemText,
  SCHEDULES_HINT,
  scheduleBadge,
} from "./scheduleText";

/** Owners: profile runs that repeat daily or weekly; pause, resume or remove them. */
export function ScheduledRuns({ value }: { value: Case }) {
  const id = useId();
  const open = value.status === "open";
  const [items, setItems] = useState<ScanSchedule[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [removing, setRemoving] = useState<ScanSchedule | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    listSchedules(value.id, { signal: controller.signal }).then(
      (loaded) => {
        setItems(loaded);
        setLoadError(null);
      },
      (caught: unknown) => {
        if (caught instanceof RequestAbortedError) return;
        setLoadError(describeCaseError(caught));
      },
    );
    return () => {
      controller.abort();
    };
  }, [value.id, attempt]);

  const replace = (next: ScanSchedule) => {
    setItems((current) => (current ?? []).map((item) => (item.id === next.id ? next : item)));
  };

  const toggle = async (item: ScanSchedule) => {
    setBusy(item.id);
    setError(null);
    try {
      replace(await setScheduleEnabled(value.id, item.id, !item.enabled));
    } catch (caught) {
      setError(describeCaseError(caught));
    } finally {
      setBusy(null);
    }
  };

  const remove = async (item: ScanSchedule) => {
    setRemoving(null);
    setError(null);
    try {
      await deleteSchedule(value.id, item.id);
      setItems((current) => (current ?? []).filter((other) => other.id !== item.id));
    } catch (caught) {
      setError(describeCaseError(caught));
    }
  };

  return (
    <section aria-labelledby={`${id}-title`} className="section">
      <h2 id={`${id}-title`} className="section__title">
        Scheduled runs
      </h2>
      <p className="section__hint">{SCHEDULES_HINT}</p>
      <div className="form-error" role="alert">
        {error}
      </div>
      {items === null && loadError !== null && (
        <LoadError
          message={loadError}
          onRetry={() => {
            setLoadError(null);
            setAttempt((n) => n + 1);
          }}
        />
      )}
      {items !== null && items.length === 0 && (
        <p className="table__muted">No profile runs are scheduled in this case.</p>
      )}
      {items !== null && items.length > 0 && (
        <ul className="verification__list" aria-label="Scheduled runs">
          {items.map((item) => {
            const state = scheduleBadge(item);
            const name = `${item.profile_name} ${EVERY_LABELS[item.every]}`;
            const last = lastRunText(item);
            const changesPath = lastRunChangesPath(value.id, item);
            return (
              <li key={item.id} className="verification" aria-label={name}>
                <div className="verification__head">
                  <strong className="verification__domain">
                    {item.profile_name}, {EVERY_LABELS[item.every]}
                  </strong>
                  <span className="job-status" data-status={state.status}>
                    {state.label}
                  </span>
                </div>
                <p className="job__meta">On {entitiesText(item.entity_keys)}.</p>
                {item.last_problem !== null && item.enabled && (
                  <p className="job__meta">{problemText(item.last_problem)}</p>
                )}
                {last !== null && (
                  <p className="job__meta">
                    {last} {changesPath !== null && <Link to={changesPath}>See changes</Link>}
                  </p>
                )}
                {item.enabled && (
                  <p className="job__meta">
                    Next run <RelativeTime iso={item.next_run_at} />.
                  </p>
                )}
                <div className="button-row">
                  {(open || item.enabled) && (
                    <button
                      type="button"
                      className="button button--small"
                      disabled={busy === item.id}
                      aria-label={`${item.enabled ? "Pause" : "Resume"} ${name}`}
                      onClick={() => {
                        void toggle(item);
                      }}
                    >
                      {item.enabled ? "Pause" : "Resume"}
                    </button>
                  )}
                  <button
                    type="button"
                    className="button button--ghost button--small"
                    aria-label={`Remove ${name}`}
                    onClick={() => {
                      setRemoving(item);
                    }}
                  >
                    Remove
                  </button>
                </div>
              </li>
            );
          })}
        </ul>
      )}
      {removing !== null && (
        <Modal
          title={`Remove ${removing.profile_name}, ${EVERY_LABELS[removing.every]}?`}
          description="No more runs on this schedule. The runs it started, and what they found, stay in the case."
          onClose={() => {
            setRemoving(null);
          }}
        >
          <div className="dialog__actions">
            <button
              type="button"
              className="button"
              onClick={() => {
                setRemoving(null);
              }}
            >
              Cancel
            </button>
            <button
              type="button"
              className="button button--primary"
              onClick={() => {
                void remove(removing);
              }}
            >
              Remove
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}
