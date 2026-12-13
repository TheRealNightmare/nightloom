import { useId, useState, type SubmitEvent } from "react";

import type { ScanProfile } from "../../api/scans";
import { describeCaseError } from "../errors";
import {
  detectKind,
  FIRST_STEPS,
  lookupProfile,
  sourcesText,
  START_KIND_LABELS,
  START_KINDS,
  type StartKind,
} from "./startText";
import { useProfiles } from "./useProfiles";

export const FIRST_STEPS_TITLE = "This case is empty.";
export const FIRST_STEPS_INTRO =
  "Three steps get you from nothing to a map of what is public about your target.";
export const PERSON_KIND_REASON =
  "Email addresses are person-related: an owner must allow person entities in Settings first.";

export interface FirstStepsProps {
  /** Editors and owners of an open case get the form; others only the steps. */
  canEdit: boolean;
  allowPersonEntities: boolean;
  /** Adds the value as an entity of `type`, then runs `profile` on it when one is given. */
  onStart: (value: string, type: StartKind, profile: ScanProfile | null) => Promise<void>;
  /** Opens the full "Add entity" form, for every other type. */
  onMoreTypes: () => void;
  /** Opens "Find entities in text", to start from a report or a post. */
  onPasteText: () => void;
}

/**
 * An empty case's graph tab: the three steps, and one box that takes what
 * the person knows, recognises what kind it is (which they can change) and
 * adds it, looking it up with the matching built-in profile on request.
 */
export function FirstSteps({
  canEdit,
  allowPersonEntities,
  onStart,
  onMoreTypes,
  onPasteText,
}: FirstStepsProps) {
  const id = useId();
  const profiles = useProfiles();
  const [value, setValue] = useState("");
  // null: follow what the value looks like; a kind: the person chose it.
  const [chosen, setChosen] = useState<StartKind | null>(null);
  const [pending, setPending] = useState<"lookup" | "add" | null>(null);
  const [error, setError] = useState<string | null>(null);

  const kind = chosen ?? (value.trim() === "" ? "domain" : detectKind(value));
  const blocked = kind === "email" && !allowPersonEntities;
  const profile = profiles === null ? null : lookupProfile(kind, profiles);

  const start = async (lookup: boolean) => {
    if (pending !== null) return;
    if (value.trim() === "") {
      setError("Type a domain, an IP address, a company name or an email address.");
      return;
    }
    if (blocked) {
      setError(PERSON_KIND_REASON);
      return;
    }
    setPending(lookup ? "lookup" : "add");
    setError(null);
    try {
      await onStart(value.trim(), kind, lookup ? profile : null);
    } catch (caught) {
      setPending(null);
      setError(describeCaseError(caught));
    }
  };

  return (
    <section className="first-steps" aria-labelledby={`${id}-title`}>
      <div>
        <h2 id={`${id}-title`} className="first-steps__title">
          {FIRST_STEPS_TITLE}
        </h2>
        <p className="first-steps__intro">{FIRST_STEPS_INTRO}</p>
      </div>
      <ol className="first-steps__steps" aria-label="First steps">
        {FIRST_STEPS.map((step, index) => (
          <li key={step.title} className="first-steps__step">
            <span className="first-steps__number" aria-hidden="true">
              {index + 1}
            </span>
            <h3 className="first-steps__step-title">{step.title}</h3>
            <p className="first-steps__text">{step.text}</p>
          </li>
        ))}
      </ol>
      {canEdit ? (
        <form
          noValidate
          className="first-steps__form"
          aria-label="Start the case"
          onSubmit={(event: SubmitEvent<HTMLFormElement>) => {
            event.preventDefault();
            void start(profile !== null);
          }}
        >
          <label className="first-steps__label" htmlFor={`${id}-value`}>
            What do you want to look into?
          </label>
          <div className="first-steps__row">
            <input
              id={`${id}-value`}
              className="field__input first-steps__input"
              value={value}
              placeholder="example.org"
              autoComplete="off"
              spellCheck={false}
              aria-describedby={`${id}-kind-hint`}
              onChange={(event) => {
                setValue(event.target.value);
              }}
            />
            {profile !== null && (
              <button type="submit" className="button button--primary" disabled={pending !== null}>
                {pending === "lookup" ? "Adding and looking up…" : "Add and look it up"}
              </button>
            )}
            <button
              type={profile === null ? "submit" : "button"}
              className={profile === null ? "button button--primary" : "button"}
              disabled={pending !== null}
              onClick={
                profile === null
                  ? undefined
                  : () => {
                      void start(false);
                    }
              }
            >
              {pending === "add" ? "Adding…" : profile === null ? "Add it" : "Just add it"}
            </button>
          </div>
          <p id={`${id}-kind-hint`} className="field__hint">
            {value.trim() === ""
              ? "Nightloom recognises what you type; you can change it below."
              : `This looks like a ${START_KIND_LABELS[kind].toLowerCase()}.`}{" "}
            {profile !== null
              ? `Looking it up runs “${profile.name}”, which asks ${sourcesText(profile)}.`
              : value.trim() !== "" && !blocked
                ? "Once it is added, choose a source to look it up in its side panel."
                : ""}
          </p>
          <div role="group" aria-label="Kind" className="first-steps__kinds">
            {START_KINDS.map((option) => (
              <button
                key={option}
                type="button"
                className="first-steps__kind"
                aria-pressed={kind === option}
                onClick={() => {
                  setChosen(option);
                  setError(null);
                }}
              >
                {START_KIND_LABELS[option]}
              </button>
            ))}
            <button type="button" className="link-button" onClick={onMoreTypes}>
              More types…
            </button>
            <button type="button" className="link-button" onClick={onPasteText}>
              Paste text…
            </button>
          </div>
          {(error ?? (blocked ? PERSON_KIND_REASON : null)) !== null && (
            <p className="form-error" role="alert">
              {error ?? PERSON_KIND_REASON}
            </p>
          )}
        </form>
      ) : (
        <p className="first-steps__intro">
          Nothing has been added yet. Editors and owners of an open case can start it.
        </p>
      )}
    </section>
  );
}
