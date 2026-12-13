/**
 * "Find entities in text": paste text, see what it holds, tick what goes into
 * the graph. Rules find addresses and domains at once; with AI, the member's
 * provider adds names in the worker (the dialog asks again every 2 seconds).
 * Ticked findings are added through the ordinary "add entity" endpoint, one by
 * one, each with a note quoting the sentence it came from.
 */
import { useEffect, useId, useState, type SubmitEvent } from "react";

import {
  createExtraction,
  getExtraction,
  MAX_TEXT_CHARS,
  type Extraction,
  type Finding,
} from "../../api/extractions";
import { createEntity, type ApiEntity } from "../../api/graph";
import { Modal } from "../../components/Modal";
import { ENTITY_TYPE_INFO } from "../../domain/entities";
import { ProviderChoice, ProviderHint } from "../ai/providers";
import { blocked, useAiProviders, useProviderChoice } from "../ai/useAiProviders";
import { describeCaseError } from "../errors";
import {
  addedText,
  aiLabel,
  aiPrivacy,
  EXTRACT_INTRO,
  EXTRACT_TITLE,
  foundText,
  noteFor,
  personSkippedText,
} from "./extractText";

export const EXTRACT_POLL_MS = 2000;

interface ExtractDialogProps {
  caseId: string;
  allowPersonEntities: boolean;
  localOnly: boolean;
  onCancel: () => void;
  /** Keys of the entities the case has already (to say which were merged into them). */
  knownKeys: ReadonlySet<string>;
  /** After adding: the entities the API returned, and what to tell the member. */
  onAdded: (entities: ApiEntity[], message: string) => void;
}

const isPending = (extraction: Extraction) =>
  extraction.status === "queued" || extraction.status === "running";

function FindingRow({
  finding,
  checked,
  onToggle,
}: {
  finding: Finding;
  checked: boolean;
  onToggle: () => void;
}) {
  const id = useId();
  const info = ENTITY_TYPE_INFO[finding.type];
  const extra = [
    // The stored form, when it differs by more than letter case (an IDN's punycode, say).
    finding.written.toLowerCase() !== finding.value.toLowerCase() ? finding.value : null,
    finding.english === null ? null : `English: ${finding.english}`,
    finding.source === "ai" ? "found by AI" : null,
  ].filter((part) => part !== null);
  return (
    <li className="extract__finding">
      <input id={id} type="checkbox" checked={checked} onChange={onToggle} />
      <label htmlFor={id} className="extract__label">
        <span className="extract__type" style={{ color: info.color }}>
          {info.label}
        </span>{" "}
        <span className="extract__value">{finding.written}</span>
        {extra.length > 0 && <span className="extract__extra"> · {extra.join(" · ")}</span>}
        <q className="extract__context">{finding.context}</q>
      </label>
    </li>
  );
}

export function ExtractDialog({
  caseId,
  allowPersonEntities,
  localOnly,
  knownKeys,
  onCancel,
  onAdded,
}: ExtractDialogProps) {
  const textId = useId();
  const aiId = useId();
  const [text, setText] = useState("");
  const [useAi, setUseAi] = useState(false);
  const [extraction, setExtraction] = useState<Extraction | null>(null);
  // Keys the member unticked: everything found, now or later, starts ticked.
  const [unticked, setUnticked] = useState<ReadonlySet<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [progress, setProgress] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const providers = useAiProviders(true);
  const { usable, provider, choose } = useProviderChoice(providers, localOnly);
  const aiBlocked = blocked(providers, usable);

  const pending = extraction !== null && isPending(extraction);
  const extractionId = extraction?.id ?? null;
  useEffect(() => {
    if (!pending || extractionId === null) return;
    const controller = new AbortController();
    const timer = setInterval(() => {
      getExtraction(caseId, extractionId, { signal: controller.signal }).then(setExtraction, () => {
        // A missed poll is retried at the next tick.
      });
    }, EXTRACT_POLL_MS);
    return () => {
      clearInterval(timer);
      controller.abort();
    };
  }, [caseId, extractionId, pending]);

  const find = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (text.trim() === "") return;
    const withAi = useAi && !aiBlocked && provider !== null;
    setBusy(true);
    setError(null);
    createExtraction(caseId, text, withAi, withAi ? provider.id : null).then(
      (created) => {
        setBusy(false);
        setUnticked(new Set());
        setExtraction(created);
      },
      (failure: unknown) => {
        setBusy(false);
        setError(describeCaseError(failure));
      },
    );
  };

  const chosen = extraction?.findings.filter((f) => !unticked.has(f.key)) ?? [];

  const add = async () => {
    setBusy(true);
    setError(null);
    const added: ApiEntity[] = [];
    const failures: string[] = [];
    for (const [index, finding] of chosen.entries()) {
      setProgress(`Adding ${String(index + 1)} of ${String(chosen.length)}…`);
      try {
        added.push(
          await createEntity(caseId, {
            type: finding.type,
            value: finding.value,
            note: noteFor(finding),
          }),
        );
      } catch (failure) {
        failures.push(`${finding.written}: ${describeCaseError(failure)}`);
      }
    }
    setBusy(false);
    setProgress(null);
    if (failures.length > 0 && added.length === 0) {
      setError(failures.join(" "));
      return;
    }
    const existed = added.filter((entity) => knownKeys.has(entity.key)).length;
    onAdded(added, addedText(added.length - existed, existed, failures.length));
  };

  const toggle = (key: string) => {
    setUnticked((current) => {
      const next = new Set(current);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  return (
    <Modal title={EXTRACT_TITLE} description={EXTRACT_INTRO} onClose={onCancel} wide>
      {extraction === null ? (
        <form className="dialog__form extract" aria-label={EXTRACT_TITLE} onSubmit={find}>
          <div className="field">
            <label className="field__label" htmlFor={textId}>
              Text
            </label>
            <textarea
              id={textId}
              className="field__input extract__text"
              rows={10}
              maxLength={MAX_TEXT_CHARS}
              value={text}
              onChange={(event) => {
                setText(event.target.value);
              }}
            />
            <p className="field__hint">
              {text.length.toLocaleString("en")} of {MAX_TEXT_CHARS.toLocaleString("en")}{" "}
              characters.
            </p>
          </div>
          <div className="extract__ai">
            <input
              id={aiId}
              type="checkbox"
              checked={useAi && !aiBlocked}
              disabled={aiBlocked}
              onChange={(event) => {
                setUseAi(event.target.checked);
              }}
            />
            <label htmlFor={aiId}>{aiLabel(allowPersonEntities)}</label>
          </div>
          <ProviderHint state={providers} usable={usable} localOnly={localOnly} />
          {useAi && !aiBlocked && (
            <>
              <ProviderChoice usable={usable} provider={provider} onChoose={choose} />
              <p className="field__hint">{aiPrivacy(allowPersonEntities)}</p>
            </>
          )}
          {error !== null && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <div className="dialog__actions">
            <button type="button" className="button" onClick={onCancel}>
              Cancel
            </button>
            <button
              type="submit"
              className="button button--primary"
              disabled={busy || text.trim() === ""}
            >
              {busy ? "Looking…" : "Find entities"}
            </button>
          </div>
        </form>
      ) : (
        <div className="extract">
          <p className="extract__summary" role="status">
            {foundText(extraction.findings)}
            {pending && (
              <>
                {" "}
                Finding names with {extraction.preset_title ?? "AI"} · {extraction.model ?? ""}…
              </>
            )}
          </p>
          {extraction.status === "failed" && (
            <p className="form-error">
              Finding names failed: {extraction.error ?? "no reason given."}
            </p>
          )}
          {extraction.truncated && (
            <p className="field__hint">The model read only the first 20,000 characters.</p>
          )}
          {personSkippedText(extraction.person_skipped) !== null && (
            <p className="field__hint">{personSkippedText(extraction.person_skipped)}</p>
          )}
          {extraction.findings.length > 0 && (
            <ul className="extract__findings" aria-label="Found in the text">
              {extraction.findings.map((finding) => (
                <FindingRow
                  key={finding.key}
                  finding={finding}
                  checked={!unticked.has(finding.key)}
                  onToggle={() => {
                    toggle(finding.key);
                  }}
                />
              ))}
            </ul>
          )}
          {progress !== null && (
            <p className="field__hint" role="status">
              {progress}
            </p>
          )}
          {error !== null && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <div className="dialog__actions">
            <button
              type="button"
              className="button"
              disabled={busy}
              onClick={() => {
                setExtraction(null);
              }}
            >
              Back to the text
            </button>
            <button
              type="button"
              className="button button--primary"
              disabled={busy || chosen.length === 0}
              onClick={() => {
                void add();
              }}
            >
              {chosen.length === 1
                ? "Add 1 to the case"
                : `Add ${String(chosen.length)} to the case`}
            </button>
          </div>
        </div>
      )}
    </Modal>
  );
}
