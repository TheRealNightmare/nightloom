import { useEffect, useId, useState } from "react";

import { RequestAbortedError } from "../../api/client";
import type { Pattern } from "../../api/patterns";
import { getProfiles, MAX_RUN_ENTITIES, type ScanProfile, type ScanRun } from "../../api/scans";
import type { ScanSchedule, ScheduleEvery } from "../../api/schedules";
import type { EntityNode } from "../../domain/entities";
import { describeCaseError } from "../errors";
import { entitiesText, EVERY_LABELS, REPEAT_HINT } from "../scheduleText";
import { USE_RECENT_LABEL } from "./RunShuttles";
import { describeJobError } from "./jobText";
import { stepOnText } from "./patternText";
import { PIVOT_HINT, PIVOT_INFRASTRUCTURE_HINT, PIVOT_LABEL, runStartedText } from "./runText";
import type { RunOptions } from "./useCaseRuns";

export const NO_PROFILES_MESSAGE = "No profile or pattern has a Shuttle for this type of entity.";
export const TOO_MANY_ENTITIES_MESSAGE = `A profile runs on at most ${String(MAX_RUN_ENTITIES)} entities. Select fewer.`;
export const PROFILE_RECENT_HINT =
  "Shuttles that keep their results reuse recent ones for the same entity instead of asking again.";

type Load =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; profiles: ScanProfile[]; patterns: Pattern[] };

/** What can be run: a profile, or a pattern (its ID is a profile's or a pattern's). */
type Choice = { kind: "profile"; item: ScanProfile } | { kind: "pattern"; item: Pattern };
const choiceValue = (choice: Choice) => `${choice.kind}:${choice.item.id}`;

export interface RunProfileProps {
  /** The entities to run on: the selected one, or a multi-selection. */
  entities: readonly EntityNode[];
  /** Runs a profile, or a pattern with `options.pattern`. */
  onRun: (profile: { id: string }, entityKeys: string[], options: RunOptions) => Promise<ScanRun>;
  /** Whether the case's owners allow auto-pivot (offers "Pivot from here"). */
  allowPivot?: boolean;
  /** Owners of an open case: also offers to repeat the run daily or weekly. */
  onSchedule?:
    | ((profile: ScanProfile, entityKeys: string[], every: ScheduleEvery) => Promise<ScanSchedule>)
    | undefined;
}

/** Choose a scan profile or a pattern and run it on the selected entities. */
export function RunProfile({ entities, onRun, allowPivot = false, onSchedule }: RunProfileProps) {
  const id = useId();
  const [load, setLoad] = useState<Load>({ kind: "loading" });
  const [chosen, setChosen] = useState<string | null>(null);
  const [useRecent, setUseRecent] = useState(true);
  const [repeat, setRepeat] = useState<ScheduleEvery | "once">("once");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [started, setStarted] = useState<string | null>(null);

  useEffect(() => {
    let current = true;
    // Patterns are optional (an older server has none), and loaded on demand.
    const patterns = import("../../api/patterns").then(
      ({ getPatterns }) => getPatterns(),
      (): Pattern[] => [],
    );
    Promise.all([getProfiles(), patterns.catch((): Pattern[] => [])]).then(
      ([profiles, patterns]) => {
        if (current) setLoad({ kind: "ready", profiles, patterns });
      },
      (caught: unknown) => {
        if (!current || caught instanceof RequestAbortedError) return;
        setLoad({ kind: "error", message: describeCaseError(caught) });
      },
    );
    return () => {
      current = false;
    };
  }, []);

  const types = new Set(entities.map((entity) => entity.type));
  const fits = (item: { input_types: readonly EntityNode["type"][] }) =>
    item.input_types.some((type) => types.has(type));
  const usable: Choice[] =
    load.kind === "ready"
      ? [
          ...load.profiles.filter(fits).map((item): Choice => ({ kind: "profile", item })),
          ...load.patterns.filter(fits).map((item): Choice => ({ kind: "pattern", item })),
        ]
      : [];
  const choice = usable.find((item) => choiceValue(item) === chosen) ?? usable[0] ?? null;
  const profile = choice?.item ?? null;
  const isPattern = choice?.kind === "pattern";
  const tooMany = entities.length > MAX_RUN_ENTITIES;
  const target =
    entities.length === 1 ? (entities[0]?.label ?? "") : `${String(entities.length)} entities`;
  const infrastructure = entities.every((entity) => entity.sensitivity === "infrastructure");
  const repeating = !isPattern && onSchedule !== undefined && repeat !== "once";

  const schedule = () => {
    if (choice?.kind !== "profile" || onSchedule === undefined || repeat === "once") return;
    setBusy(true);
    setError(null);
    setStarted(null);
    const keys = entities.map((entity) => entity.id);
    onSchedule(choice.item, keys, repeat).then(
      (created) => {
        setBusy(false);
        setStarted(
          `Scheduled ${created.profile_name} ${EVERY_LABELS[created.every]} on ${entitiesText(created.entity_keys)}; the first run starts within a minute.`,
        );
      },
      (caught: unknown) => {
        setBusy(false);
        setError(describeJobError(caught));
      },
    );
  };

  const run = (pivot: boolean) => {
    if (profile === null) return;
    setBusy(true);
    setError(null);
    setStarted(null);
    onRun(
      profile,
      entities.map((entity) => entity.id),
      { fresh: !useRecent, pivot, ...(isPattern ? { pattern: true } : {}) },
    ).then(
      (created) => {
        setBusy(false);
        setStarted(runStartedText(created));
      },
      (caught: unknown) => {
        setBusy(false);
        setError(describeJobError(caught));
      },
    );
  };

  return (
    <section className="run-profile" aria-labelledby={`${id}-title`}>
      <h3 id={`${id}-title`} className="panel__section">
        Run a profile or pattern
      </h3>
      {load.kind === "loading" && <p className="table__muted">Loading profiles…</p>}
      {load.kind === "error" && (
        <p className="form-error" role="alert">
          {load.message}
        </p>
      )}
      {load.kind === "ready" && profile === null && (
        <p className="table__muted">{NO_PROFILES_MESSAGE}</p>
      )}
      {choice !== null && profile !== null && (
        <>
          <div className="field">
            <label className="field__label" htmlFor={`${id}-profile`}>
              Profile or pattern
            </label>
            <select
              id={`${id}-profile`}
              className="field__input"
              value={choiceValue(choice)}
              onChange={(event) => {
                setChosen(event.target.value);
                setStarted(null);
                setError(null);
              }}
            >
              {(["profile", "pattern"] as const).map((kind) => {
                const group = usable.filter((item) => item.kind === kind);
                return (
                  group.length > 0 && (
                    <optgroup key={kind} label={kind === "profile" ? "Profiles" : "Patterns"}>
                      {group.map((item) => (
                        <option key={choiceValue(item)} value={choiceValue(item)}>
                          {item.item.name}
                        </option>
                      ))}
                    </optgroup>
                  )
                );
              })}
            </select>
          </div>
          {profile.description && <p className="run-profile__description">{profile.description}</p>}
          {choice.kind === "pattern" ? (
            <ol className="run-profile__steps" aria-label="Steps">
              {choice.item.steps.map((step, index) => (
                <li key={index}>
                  <span className="table__muted">{stepOnText(step, index)}: </span>
                  {step.shuttles.map((name) => (
                    <code
                      key={name}
                      className="run-profile__shuttle"
                      data-missing={profile.missing_shuttles.includes(name) || undefined}
                    >
                      {name}
                    </code>
                  ))}
                </li>
              ))}
            </ol>
          ) : (
            <p className="run-profile__shuttles">
              <span className="visually-hidden">Shuttles: </span>
              {choice.item.shuttles.map((name) => (
                <code
                  key={name}
                  className="run-profile__shuttle"
                  data-missing={profile.missing_shuttles.includes(name) || undefined}
                  title={profile.missing_shuttles.includes(name) ? "Not installed" : undefined}
                >
                  {name}
                </code>
              ))}
            </p>
          )}
          {onSchedule !== undefined && !isPattern && (
            <div className="field">
              <label className="field__label" htmlFor={`${id}-repeat`}>
                Repeat
              </label>
              <select
                id={`${id}-repeat`}
                className="field__input"
                value={repeat}
                aria-describedby={repeat === "once" ? undefined : `${id}-repeat-hint`}
                onChange={(event) => {
                  const value = event.target.value;
                  setRepeat(value === "daily" || value === "weekly" ? value : "once");
                  setStarted(null);
                  setError(null);
                }}
              >
                <option value="once">No, run once now</option>
                <option value="daily">Every day</option>
                <option value="weekly">Every week</option>
              </select>
              {repeating && (
                <p className="field__hint" id={`${id}-repeat-hint`}>
                  {REPEAT_HINT}
                </p>
              )}
            </div>
          )}
          {!repeating && (
            <div className="shuttle-card__recent">
              <label className="checkbox">
                <input
                  type="checkbox"
                  checked={useRecent}
                  aria-describedby={`${id}-recent`}
                  onChange={(event) => {
                    setUseRecent(event.target.checked);
                  }}
                />
                <span>{USE_RECENT_LABEL}</span>
              </label>
              <p className="field__hint" id={`${id}-recent`}>
                {PROFILE_RECENT_HINT}
              </p>
            </div>
          )}
          {tooMany && (
            <p className="field__hint" id={`${id}-too-many`}>
              {TOO_MANY_ENTITIES_MESSAGE}
            </p>
          )}
          <div className="button-row">
            <button
              type="button"
              className="button"
              disabled={busy || tooMany}
              aria-describedby={tooMany ? `${id}-too-many` : undefined}
              onClick={() => {
                if (repeating) schedule();
                else run(false);
              }}
            >
              {busy ? "Starting…" : repeating ? `Schedule on ${target}` : `Run on ${target}`}
            </button>
            {allowPivot && !repeating && !isPattern && (
              <button
                type="button"
                className="button button--ghost"
                disabled={busy || tooMany || !infrastructure}
                aria-describedby={`${id}-pivot`}
                onClick={() => {
                  run(true);
                }}
              >
                {PIVOT_LABEL}
              </button>
            )}
          </div>
          {allowPivot && !repeating && !isPattern && (
            <p className="field__hint" id={`${id}-pivot`}>
              {infrastructure ? PIVOT_HINT : PIVOT_INFRASTRUCTURE_HINT}
            </p>
          )}
          {started !== null && (
            <p className="shuttle-card__started" role="status">
              {started}{" "}
              {repeating ? "Manage it under Settings." : "Its progress shows above the graph."}
            </p>
          )}
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
        </>
      )}
    </section>
  );
}
