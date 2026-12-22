import { useEffect, useId, useState, type SubmitEvent } from "react";

import type { Case } from "../api/cases";
import { RequestAbortedError } from "../api/client";
import { EXPORT_REASON_MAX_LENGTH, EXPORT_REASON_MIN_LENGTH } from "../api/export";
import { listOpenctiPushes, pushToOpencti, type OpenctiPushList } from "../api/opencti";
import { LoadError } from "./Feedback";
import { REASON_TOO_SHORT } from "./graph/exportText";
import { RelativeTime } from "./RelativeTime";
import { describeCaseError } from "./errors";
import { NO_SERVERS, PUSH_HINT, pushing, pushState } from "./openctiText";

/** How often the list is read again while a push is under way. */
const POLL_MS = 3000;

/** Owners: push the case to an OpenCTI server an admin connected. */
export function OpenctiPushes({ value }: { value: Case }) {
  const id = useId();
  const [list, setList] = useState<OpenctiPushList | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [serverId, setServerId] = useState("");
  const [includePersonData, setIncludePersonData] = useState(false);
  const [reason, setReason] = useState("");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const busy = list?.items.some(pushing) ?? false;

  useEffect(() => {
    const controller = new AbortController();
    listOpenctiPushes(value.id, { signal: controller.signal }).then(
      (loaded) => {
        setList(loaded);
        setLoadError(null);
      },
      (caught: unknown) => {
        if (!(caught instanceof RequestAbortedError)) setLoadError(describeCaseError(caught));
      },
    );
    return () => {
      controller.abort();
    };
  }, [value.id, attempt]);

  // Read again while a push is queued or running, to show how it ended.
  useEffect(() => {
    if (!busy) return;
    const timer = window.setTimeout(() => {
      setAttempt((n) => n + 1);
    }, POLL_MS);
    return () => {
      window.clearTimeout(timer);
    };
  }, [busy, list]);

  const servers = list?.servers ?? [];
  const chosen = servers.some((server) => server.id === serverId)
    ? serverId
    : (servers[0]?.id ?? "");

  const push = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (pending || chosen === "") return;
    const including = includePersonData;
    if (including && reason.trim().length < EXPORT_REASON_MIN_LENGTH) {
      setError(REASON_TOO_SHORT);
      return;
    }
    setPending(true);
    setError(null);
    try {
      const created = await pushToOpencti(value.id, {
        server_id: chosen,
        include_person_data: including,
        ...(including ? { reason: reason.trim() } : {}),
      });
      setList((current) =>
        current === null ? current : { ...current, items: [created, ...current.items] },
      );
      setReason("");
      setIncludePersonData(false);
    } catch (caught) {
      setError(describeCaseError(caught));
    } finally {
      setPending(false);
    }
  };

  return (
    <section aria-labelledby={`${id}-title`} className="section">
      <h2 id={`${id}-title`} className="section__title">
        Send to OpenCTI
      </h2>
      <p className="section__hint">{PUSH_HINT}</p>
      {list === null && loadError !== null && (
        <LoadError
          message={loadError}
          onRetry={() => {
            setLoadError(null);
            setAttempt((n) => n + 1);
          }}
        />
      )}
      {list !== null && servers.length === 0 && <p className="table__muted">{NO_SERVERS}</p>}
      {list !== null && servers.length > 0 && (
        <form
          noValidate
          className="webhook__add"
          aria-label="Push to OpenCTI"
          onSubmit={(event) => {
            void push(event);
          }}
        >
          <div className="field">
            <label className="field__label" htmlFor={`${id}-server`}>
              OpenCTI server
            </label>
            <select
              id={`${id}-server`}
              className="field__input"
              value={chosen}
              onChange={(event) => {
                setServerId(event.target.value);
              }}
            >
              {servers.map((server) => (
                <option key={server.id} value={server.id}>
                  {server.name}
                </option>
              ))}
            </select>
          </div>
          <label className="checkbox">
            <input
              type="checkbox"
              checked={includePersonData}
              onChange={(event) => {
                setIncludePersonData(event.target.checked);
              }}
            />
            <span>Include person-related data (your reason is recorded in the activity)</span>
          </label>
          {includePersonData && (
            <div className="field">
              <label className="field__label" htmlFor={`${id}-reason`}>
                Reason
              </label>
              <textarea
                id={`${id}-reason`}
                className="field__input field__textarea"
                rows={2}
                maxLength={EXPORT_REASON_MAX_LENGTH}
                value={reason}
                aria-describedby={`${id}-reason-hint`}
                onChange={(event) => {
                  setReason(event.target.value);
                }}
              />
              <p className="field__hint" id={`${id}-reason-hint`}>
                Why OpenCTI needs the real values (at least {EXPORT_REASON_MIN_LENGTH} characters).
              </p>
            </div>
          )}
          <div className="button-row">
            <button type="submit" className="button" disabled={pending || busy}>
              {pending ? "Pushing…" : busy ? "Push under way…" : "Push to OpenCTI"}
            </button>
          </div>
        </form>
      )}
      <div className="form-error" role="alert">
        {error}
      </div>
      {list !== null && list.items.length > 0 && (
        <ul className="verification__list" aria-label="OpenCTI pushes">
          {list.items.map((item) => (
            <li key={item.id} className="verification">
              <div className="verification__head">
                <strong className="verification__domain">{item.server_name}</strong>
                <span
                  className="job-status"
                  data-status={
                    item.status === "done"
                      ? "succeeded"
                      : item.status === "failed"
                        ? "failed"
                        : "running"
                  }
                >
                  {pushState(item)}
                </span>
              </div>
              <p className="job__meta">
                <RelativeTime iso={item.created_at} />
                {item.include_person_data ? " · with person-related data" : " · redacted"}
                {item.link !== null && (
                  <>
                    {" · "}
                    <a href={item.link} target="_blank" rel="noopener noreferrer">
                      Open OpenCTI's imports
                    </a>
                  </>
                )}
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
