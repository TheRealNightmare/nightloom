import { useEffect, useId, useState, type SubmitEvent } from "react";

import { RequestAbortedError } from "../api/client";
import {
  createPattern,
  deletePattern,
  listPatterns,
  MAX_PATTERN_JOBS,
  MAX_STEPS,
  STEP_INPUTS,
  updatePattern,
  type Pattern,
  type PatternInput,
  type PatternStep,
} from "../api/patterns";
import { listAllShuttles, type ShuttleInfo } from "../api/shuttles";
import { useDocumentTitle } from "../app/documentTitle";
import { useAuth } from "../auth/context";
import { LoadError, Loading } from "../cases/Feedback";
import { STEP_INPUT_LABELS, stepOnText } from "../cases/graph/patternText";
import { Modal } from "../components/Modal";
import { ENTITY_TYPE_INFO, type EntityType } from "../domain/entities";
import { describePatternError } from "./errors";

export const PATTERNS_HINT = `A pattern is a playbook: steps that run Shuttles one after another, each on what the steps before it found. Run one from a case's graph with “Run a profile or pattern”. A run plans at most ${String(MAX_PATTERN_JOBS)} jobs.`;
export const FOUND_STEP_HINT =
  "On what earlier steps found, only passive Shuttles that don't look for people can run, and found people are never taken further.";

type Editing = { kind: "new"; from: Pattern | null } | { kind: "edit"; pattern: Pattern };

const emptyStep = (on: PatternStep["on"]): PatternStep => ({ shuttles: [], on, types: [] });

/** Which Shuttles may run in a step: never active ones; on found entities, no visits or people. */
function allowedShuttles(shuttles: readonly ShuttleInfo[], step: PatternStep): ShuttleInfo[] {
  return shuttles.filter(
    (shuttle) =>
      shuttle.mode !== "active" &&
      (step.on === "start" || (shuttle.mode === "passive" && shuttle.sensitivity !== "person")),
  );
}

function StepEditor({
  step,
  index,
  shuttles,
  onChange,
  onRemove,
}: {
  step: PatternStep;
  index: number;
  shuttles: readonly ShuttleInfo[];
  onChange: (step: PatternStep) => void;
  onRemove: (() => void) | undefined;
}) {
  const id = useId();
  const allowed = allowedShuttles(shuttles, step);
  const accepted = new Set<EntityType>(
    shuttles
      .filter((shuttle) => step.shuttles.includes(shuttle.name))
      .flatMap((shuttle) => shuttle.input_types),
  );
  const typeChoices = [...accepted].sort();
  return (
    <fieldset className="field pattern-step">
      <legend className="field__label">Step {index + 1}</legend>
      {index === 0 ? (
        <p className="field__hint">Runs on the entities you start it on.</p>
      ) : (
        <div className="field">
          <label className="field__label" htmlFor={`${id}-on`}>
            Runs on
          </label>
          <select
            id={`${id}-on`}
            className="field__input"
            value={step.on}
            onChange={(event) => {
              const on = STEP_INPUTS.find((value) => value === event.target.value) ?? "previous";
              const next = { ...step, on };
              const names = new Set(allowedShuttles(shuttles, next).map((s) => s.name));
              onChange({ ...next, shuttles: step.shuttles.filter((name) => names.has(name)) });
            }}
          >
            {STEP_INPUTS.map((value) => (
              <option key={value} value={value}>
                {STEP_INPUT_LABELS[value]}
              </option>
            ))}
          </select>
          {step.on !== "start" && <p className="field__hint">{FOUND_STEP_HINT}</p>}
        </div>
      )}
      <div
        className="pattern-step__choices"
        role="group"
        aria-label={`Step ${String(index + 1)} Shuttles`}
      >
        {allowed.map((shuttle) => (
          <label key={shuttle.name} className="checkbox choice">
            <input
              type="checkbox"
              checked={step.shuttles.includes(shuttle.name)}
              onChange={(event) => {
                const on = event.target.checked;
                const names = on
                  ? [...step.shuttles, shuttle.name]
                  : step.shuttles.filter((name) => name !== shuttle.name);
                const still = new Set(
                  shuttles.filter((s) => names.includes(s.name)).flatMap((s) => s.input_types),
                );
                onChange({
                  ...step,
                  shuttles: names,
                  types: step.types.filter((type) => still.has(type)),
                });
              }}
            />
            <span>
              {shuttle.title} <code>{shuttle.name}</code>
            </span>
          </label>
        ))}
      </div>
      {typeChoices.length > 1 && (
        <div role="group" aria-label={`Step ${String(index + 1)} types`}>
          <p className="field__hint">Only these types (optional; none ticked: every type):</p>
          {typeChoices.map((type) => (
            <label key={type} className="checkbox choice choice--inline">
              <input
                type="checkbox"
                checked={step.types.includes(type)}
                onChange={(event) => {
                  const on = event.target.checked;
                  onChange({
                    ...step,
                    types: on ? [...step.types, type] : step.types.filter((t) => t !== type),
                  });
                }}
              />
              <span>{ENTITY_TYPE_INFO[type].plural}</span>
            </label>
          ))}
        </div>
      )}
      {onRemove && (
        <button type="button" className="button button--ghost button--small" onClick={onRemove}>
          Remove step {index + 1}
        </button>
      )}
    </fieldset>
  );
}

/** The form for a new pattern (possibly a copy), or for changing one of yours. */
function PatternDialog({
  editing,
  shuttles,
  onSaved,
  onClose,
}: {
  editing: Editing;
  shuttles: readonly ShuttleInfo[];
  onSaved: (pattern: Pattern) => void;
  onClose: () => void;
}) {
  const id = useId();
  const initial = editing.kind === "edit" ? editing.pattern : editing.from;
  const [name, setName] = useState(
    editing.kind === "new" && initial !== null ? `Copy of ${initial.name}` : (initial?.name ?? ""),
  );
  const [description, setDescription] = useState(initial?.description ?? "");
  const [steps, setSteps] = useState<PatternStep[]>(
    initial ? initial.steps.map((step) => ({ ...step })) : [emptyStep("start")],
  );
  const [shared, setShared] = useState(editing.kind === "edit" ? editing.pattern.shared : false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (pending) return;
    if (name.trim() === "") {
      setError("Give the pattern a name.");
      return;
    }
    const empty = steps.findIndex((step) => step.shuttles.length === 0);
    if (empty >= 0) {
      setError(`Choose at least one Shuttle for step ${String(empty + 1)}.`);
      return;
    }
    const input: PatternInput = { name, description, steps, shared };
    setPending(true);
    setError(null);
    try {
      onSaved(
        editing.kind === "edit"
          ? await updatePattern(editing.pattern.id, input)
          : await createPattern(input),
      );
    } catch (caught) {
      setError(describePatternError(caught));
      setPending(false);
    }
  };

  return (
    <Modal
      title={editing.kind === "edit" ? `Edit ${editing.pattern.name}` : "New pattern"}
      onClose={onClose}
      wide
    >
      <form
        noValidate
        onSubmit={(event) => {
          void submit(event);
        }}
      >
        <div className="field">
          <label className="field__label" htmlFor={`${id}-name`}>
            Name
          </label>
          <input
            id={`${id}-name`}
            className="field__input"
            maxLength={60}
            value={name}
            onChange={(event) => {
              setName(event.target.value);
            }}
          />
        </div>
        <div className="field">
          <label className="field__label" htmlFor={`${id}-description`}>
            Description
          </label>
          <textarea
            id={`${id}-description`}
            className="field__input"
            maxLength={300}
            rows={2}
            value={description}
            onChange={(event) => {
              setDescription(event.target.value);
            }}
          />
        </div>
        {steps.map((step, index) => (
          <StepEditor
            key={index}
            step={step}
            index={index}
            shuttles={shuttles}
            onChange={(changed) => {
              setSteps((current) => current.map((item, i) => (i === index ? changed : item)));
            }}
            onRemove={
              index === 0
                ? undefined
                : () => {
                    setSteps((current) => current.filter((_, i) => i !== index));
                  }
            }
          />
        ))}
        {steps.length < MAX_STEPS && (
          <button
            type="button"
            className="button button--ghost"
            onClick={() => {
              setSteps((current) => [...current, emptyStep("previous")]);
            }}
          >
            Add a step
          </button>
        )}
        <label className="checkbox">
          <input
            type="checkbox"
            checked={shared}
            onChange={(event) => {
              setShared(event.target.checked);
            }}
          />
          <span>Share with everyone on this Nightloom (only you can change it)</span>
        </label>
        <div className="form-error" role="alert">
          {error}
        </div>
        <div className="dialog__actions">
          <button type="button" className="button" onClick={onClose}>
            Cancel
          </button>
          <button type="submit" className="button button--primary" disabled={pending}>
            {pending ? "Saving…" : "Save pattern"}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function whose(pattern: Pattern): string {
  if (pattern.built_in) return "built in";
  if (pattern.mine) return pattern.shared ? "yours · shared" : "yours · only you";
  return `shared by ${pattern.owner_name ?? "a former user"}`;
}

/** /patterns: built-in, your own and shared patterns; analysts and admins save their own. */
export function PatternsPage() {
  useDocumentTitle("Patterns");
  const { state } = useAuth();
  const role = state.status === "signed_in" ? state.user.role : null;
  const canAuthor = role === "admin" || role === "analyst";
  const [patterns, setPatterns] = useState<Pattern[] | null>(null);
  const [shuttles, setShuttles] = useState<ShuttleInfo[]>([]);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [deleting, setDeleting] = useState<Pattern | null>(null);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      listPatterns({ signal: controller.signal }),
      listAllShuttles({ signal: controller.signal }),
    ]).then(
      ([loaded, installed]) => {
        setPatterns(loaded);
        setShuttles(installed);
        setLoadError(null);
      },
      (caught: unknown) => {
        if (!(caught instanceof RequestAbortedError)) setLoadError(describePatternError(caught));
      },
    );
    return () => {
      controller.abort();
    };
  }, [attempt]);

  const remove = async (pattern: Pattern) => {
    setDeleting(null);
    setError(null);
    setNotice(null);
    try {
      await deletePattern(pattern.id);
      setNotice(`Deleted “${pattern.name}”.`);
      setAttempt((n) => n + 1);
    } catch (caught) {
      setError(describePatternError(caught));
    }
  };

  return (
    <main className="page">
      <div className="page__header">
        <h1 className="page__title">Patterns</h1>
        {canAuthor && (
          <button
            type="button"
            className="button button--primary"
            disabled={patterns === null}
            onClick={() => {
              setEditing({ kind: "new", from: null });
            }}
          >
            New pattern
          </button>
        )}
      </div>
      <p className="section__hint">{PATTERNS_HINT}</p>
      {notice !== null && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
      {patterns === null && loadError !== null ? (
        <LoadError
          message={loadError}
          onRetry={() => {
            setLoadError(null);
            setAttempt((n) => n + 1);
          }}
        />
      ) : (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {patterns === null && loadError === null && <Loading label="Loading patterns…" />}
      {patterns !== null && (
        <div className="table-scroll">
          <table className="table" aria-label="Patterns">
            <thead>
              <tr>
                <th scope="col">Pattern</th>
                <th scope="col">Steps</th>
                <th scope="col">Starts on</th>
                <th scope="col">
                  <span className="visually-hidden">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {patterns.map((pattern) => (
                <tr key={pattern.id}>
                  <td>
                    <strong>{pattern.name}</strong>
                    <span className="table__muted"> · {whose(pattern)}</span>
                    {pattern.description && (
                      <div className="table__muted">{pattern.description}</div>
                    )}
                  </td>
                  <td>
                    <ol className="pattern-steps">
                      {pattern.steps.map((step, index) => (
                        <li key={index}>
                          {step.shuttles.map((name, i) => (
                            <span key={name}>
                              {i > 0 && ", "}
                              <code>{name}</code>
                              {pattern.missing_shuttles.includes(name) && (
                                <span className="table__muted"> (not installed)</span>
                              )}
                            </span>
                          ))}{" "}
                          <span className="table__muted">{stepOnText(step, index)}</span>
                        </li>
                      ))}
                    </ol>
                  </td>
                  <td>
                    {pattern.input_types.map((type) => ENTITY_TYPE_INFO[type].label).join(", ") ||
                      "—"}
                  </td>
                  <td className="table__actions">
                    {pattern.mine && (
                      <button
                        type="button"
                        className="button button--ghost button--small"
                        aria-label={`Edit ${pattern.name}`}
                        onClick={() => {
                          setEditing({ kind: "edit", pattern });
                        }}
                      >
                        Edit
                      </button>
                    )}
                    {canAuthor && (
                      <button
                        type="button"
                        className="button button--ghost button--small"
                        aria-label={`Save a copy of ${pattern.name}`}
                        onClick={() => {
                          setEditing({ kind: "new", from: pattern });
                        }}
                      >
                        Save a copy
                      </button>
                    )}
                    {!pattern.built_in && (pattern.mine || role === "admin") && (
                      <button
                        type="button"
                        className="button button--ghost button--small"
                        aria-label={`Delete ${pattern.name}`}
                        onClick={() => {
                          setDeleting(pattern);
                        }}
                      >
                        Delete
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {editing !== null && (
        <PatternDialog
          editing={editing}
          shuttles={shuttles}
          onClose={() => {
            setEditing(null);
          }}
          onSaved={(saved) => {
            setEditing(null);
            setNotice(`Saved “${saved.name}”.`);
            setAttempt((n) => n + 1);
          }}
        />
      )}
      {deleting !== null && (
        <Modal
          title={`Delete “${deleting.name}”?`}
          description={
            deleting.mine
              ? "Runs that used it keep its name. This cannot be undone."
              : `It belongs to ${deleting.owner_name ?? "another user"}; it disappears for everyone. This cannot be undone.`
          }
          onClose={() => {
            setDeleting(null);
          }}
        >
          <div className="dialog__actions">
            <button
              type="button"
              className="button"
              onClick={() => {
                setDeleting(null);
              }}
            >
              Cancel
            </button>
            <button
              type="button"
              className="button button--danger"
              onClick={() => {
                void remove(deleting);
              }}
            >
              Delete
            </button>
          </div>
        </Modal>
      )}
    </main>
  );
}
