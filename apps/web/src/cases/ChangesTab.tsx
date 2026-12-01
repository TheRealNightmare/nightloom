import { useEffect, useId, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router";

import { listMembers, type Member } from "../api/cases";
import {
  CHANGE_KINDS,
  isChangeKind,
  listChanges,
  type Change,
  type ChangeCounts,
  type ChangeKind,
} from "../api/changes";
import { RequestAbortedError } from "../api/client";
import { useCase } from "./caseContext";
import {
  CHANGE_RANGES,
  changeAuthor,
  changeDay,
  changeWindow,
  countsSummary,
  dayHeading,
  describeChange,
  ENTITY_PARAM,
  isChangeRange,
  KIND_LABELS,
  keyValue,
  RANGE_LABELS,
  type ChangeRange,
} from "./changesText";
import { describeCaseError } from "./errors";
import { LoadError, Loading } from "./Feedback";
import { RelativeTime } from "./RelativeTime";

export const CHANGES_PAGE_SIZE = 50;

/** "Last 7 days" counts from when the request is made. */
function windowFromNow(range: ChangeRange, from: string, to: string) {
  return changeWindow(range, Date.now(), from, to);
}

/** The kinds in `kindKey` (comma-separated), in their usual order. */
function kindsOf(kindKey: string): ChangeKind[] {
  const listed = kindKey.split(",");
  return CHANGE_KINDS.filter((kind) => listed.includes(kind));
}

interface Loaded {
  items: Change[];
  next: string | null;
  counts: ChangeCounts;
  /** The window asked for: later pages ask for the same one. */
  span: { since: string | null; until: string | null };
}

/**
 * `/cases/:id/changes`: what jobs and editors added to the graph or changed
 * in it, newest first, grouped by day (any member). The window, the kinds and
 * one entity live in the query string, so a view of the history can be shared.
 */
export function ChangesTab() {
  const { case: current } = useCase();
  const id = useId();
  const [params, setParams] = useSearchParams();
  const rangeParam = params.get("range");
  const range: ChangeRange = isChangeRange(rangeParam) ? rangeParam : "all";
  const from = params.get("from") ?? "";
  const to = params.get("to") ?? "";
  const kindParams = params.getAll("kind");
  // As text, so the list is the same value from one render to the next.
  const kindKey = CHANGE_KINDS.filter((kind) => kindParams.includes(kind)).join(",");
  const kinds = kindsOf(kindKey);
  const entity = params.get(ENTITY_PARAM);
  const [members, setMembers] = useState<Member[]>([]);
  const [loadingMore, setLoadingMore] = useState(false);
  const [attempt, setAttempt] = useState(0);
  // Results belong to the request that asked for them: while another is
  // loading they are not shown.
  const requestKey = JSON.stringify([current.id, range, from, to, kindKey, entity, attempt]);
  const [result, setResult] = useState<{
    key: string;
    loaded: Loaded | null;
    error: string | null;
  } | null>(null);
  const fresh = result?.key === requestKey ? result : null;
  const loaded = fresh?.loaded ?? null;
  const error = fresh?.error ?? null;

  useEffect(() => {
    const controller = new AbortController();
    const span = windowFromNow(range, from, to);
    listChanges(
      current.id,
      { ...span, kinds: kindsOf(kindKey), entity, limit: CHANGES_PAGE_SIZE },
      { signal: controller.signal },
    ).then(
      (page) => {
        setResult({
          key: requestKey,
          loaded: { items: page.items, next: page.next_cursor, counts: page.counts, span },
          error: null,
        });
      },
      (caught: unknown) => {
        if (caught instanceof RequestAbortedError) return;
        setResult({ key: requestKey, loaded: null, error: describeCaseError(caught) });
      },
    );
    return () => {
      controller.abort();
    };
  }, [requestKey, current.id, range, from, to, kindKey, entity]);

  useEffect(() => {
    const controller = new AbortController();
    // Only for names instead of "someone"; the list works without them.
    listMembers(current.id, { signal: controller.signal }).then(setMembers, () => undefined);
    return () => {
      controller.abort();
    };
  }, [current.id]);

  const update = (change: (next: URLSearchParams) => void) => {
    setParams(
      (previous) => {
        const next = new URLSearchParams(previous);
        change(next);
        return next;
      },
      { replace: true },
    );
  };

  const loadMore = async () => {
    if (!loaded?.next || loadingMore) return;
    setLoadingMore(true);
    try {
      const page = await listChanges(current.id, {
        ...loaded.span,
        kinds,
        entity,
        limit: CHANGES_PAGE_SIZE,
        cursor: loaded.next,
      });
      setResult({
        key: requestKey,
        loaded: { ...loaded, items: [...loaded.items, ...page.items], next: page.next_cursor },
        error: null,
      });
    } catch (caught) {
      setResult({ key: requestKey, loaded, error: describeCaseError(caught) });
    } finally {
      setLoadingMore(false);
    }
  };

  const days = useMemo(() => {
    const groups: { day: string; items: Change[] }[] = [];
    for (const change of loaded?.items ?? []) {
      const day = changeDay(change.observed_at);
      const last = groups.at(-1);
      if (last?.day === day) last.items.push(change);
      else groups.push({ day, items: [change] });
    }
    return groups;
  }, [loaded]);

  const graphLink = (key: string) =>
    `/cases/${encodeURIComponent(current.id)}/graph?${ENTITY_PARAM}=${encodeURIComponent(key)}`;

  return (
    <section aria-labelledby={`${id}-title`} className="section">
      <h2 id={`${id}-title`} className="section__title">
        Changes
      </h2>
      <p className="section__hint">
        What jobs and editors added to the graph or changed in it, by when it was observed. Times
        are in UTC.
      </p>
      <div className="changes-filters">
        <div className="field field--inline">
          <label className="field__label" htmlFor={`${id}-range`}>
            When
          </label>
          <select
            id={`${id}-range`}
            className="field__input"
            value={range}
            onChange={(event) => {
              const value = event.target.value;
              update((next) => {
                if (value === "all") next.delete("range");
                else next.set("range", value);
                if (value !== "custom") {
                  next.delete("from");
                  next.delete("to");
                }
              });
            }}
          >
            {CHANGE_RANGES.map((value) => (
              <option key={value} value={value}>
                {RANGE_LABELS[value]}
              </option>
            ))}
          </select>
        </div>
        {range === "custom" && (
          <>
            <div className="field field--inline">
              <label className="field__label" htmlFor={`${id}-from`}>
                From
              </label>
              <input
                id={`${id}-from`}
                type="date"
                className="field__input"
                value={from}
                max={to || undefined}
                onChange={(event) => {
                  const value = event.target.value;
                  update((next) => {
                    if (value) next.set("from", value);
                    else next.delete("from");
                  });
                }}
              />
            </div>
            <div className="field field--inline">
              <label className="field__label" htmlFor={`${id}-to`}>
                To
              </label>
              <input
                id={`${id}-to`}
                type="date"
                className="field__input"
                value={to}
                min={from || undefined}
                onChange={(event) => {
                  const value = event.target.value;
                  update((next) => {
                    if (value) next.set("to", value);
                    else next.delete("to");
                  });
                }}
              />
            </div>
          </>
        )}
        <fieldset className="changes-filters__kinds">
          <legend className="field__label">Show</legend>
          {CHANGE_KINDS.map((kind) => (
            <label key={kind} className="checkbox">
              <input
                type="checkbox"
                // No kind chosen means all of them.
                checked={kinds.length === 0 || kinds.includes(kind)}
                onChange={(event) => {
                  const shown = kinds.length === 0 ? [...CHANGE_KINDS] : [...kinds];
                  const next: ChangeKind[] = event.target.checked
                    ? [...shown, kind]
                    : shown.filter((other) => other !== kind);
                  update((query) => {
                    query.delete("kind");
                    const all = CHANGE_KINDS.every((candidate) => next.includes(candidate));
                    // Unticking the last one shows everything again.
                    if (!all && next.length > 0) {
                      for (const value of CHANGE_KINDS.filter((candidate) =>
                        next.includes(candidate),
                      )) {
                        query.append("kind", value);
                      }
                    }
                  });
                }}
              />
              <span>{KIND_LABELS[kind]}</span>
            </label>
          ))}
        </fieldset>
      </div>
      {entity !== null && (
        <p className="changes-entity">
          Only <code>{keyValue(entity)}</code> and its relationships.{" "}
          <button
            type="button"
            className="link-button"
            onClick={() => {
              update((next) => {
                next.delete(ENTITY_PARAM);
              });
            }}
          >
            Show every entity
          </button>
        </p>
      )}
      {loaded === null && error === null && <Loading label="Loading changes…" />}
      {loaded !== null && (
        <p className="changes-summary" aria-live="polite">
          {countsSummary(loaded.counts)}
        </p>
      )}
      {loaded?.items.length === 0 && (
        <p className="section__hint">
          Nothing changed in this window.{" "}
          {kindParams.some(isChangeKind) || entity !== null || range !== "all"
            ? "Try a wider one."
            : "Changes are recorded from version 0.5.0 on: run a Shuttle or add an entity."}
        </p>
      )}
      {days.map(({ day, items }) => (
        <section key={day} className="changes-day" aria-labelledby={`${id}-${day}`}>
          <h3 id={`${id}-${day}`} className="section__subtitle">
            {dayHeading(day)}
          </h3>
          <ol className="activity">
            {items.map((change) => {
              const sentence = describeChange(change);
              return (
                <li key={change.id} className="activity__item" data-kind={change.kind}>
                  <p className="activity__text">
                    <span className="activity__actor">{sentence.action}</span>{" "}
                    <button
                      type="button"
                      className="link-button changes-subject"
                      title="Show only this entity's changes"
                      onClick={() => {
                        update((next) => {
                          next.set(ENTITY_PARAM, change.entity_key);
                        });
                      }}
                    >
                      {sentence.subject}
                    </button>{" "}
                    {sentence.detail}
                  </p>
                  <p className="activity__meta">
                    <span>{changeAuthor(change, members)}</span>
                    <span aria-hidden="true">·</span>
                    <RelativeTime iso={change.observed_at} />
                    <span aria-hidden="true">·</span>
                    <Link to={graphLink(change.entity_key)}>Show in graph</Link>
                  </p>
                </li>
              );
            })}
          </ol>
        </section>
      ))}
      {error !== null &&
        (loaded === null ? (
          <LoadError
            message={error}
            onRetry={() => {
              setAttempt((n) => n + 1);
            }}
          />
        ) : (
          <p className="form-error" role="alert">
            {error}
          </p>
        ))}
      {loaded?.next && (
        <div className="load-more">
          <button
            type="button"
            className="button"
            disabled={loadingMore}
            onClick={() => {
              void loadMore();
            }}
          >
            {loadingMore ? "Loading…" : "Load more"}
          </button>
        </div>
      )}
    </section>
  );
}
