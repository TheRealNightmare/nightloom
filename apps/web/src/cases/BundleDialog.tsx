/**
 * Download an evidence bundle (owners): tick the files to hand over (all of
 * them, or those attached to the entity the tab shows), then download one ZIP.
 * The API's checks run first, since a download link cannot show an error.
 */
import { useEffect, useState, type SubmitEvent } from "react";

import { ContentTooLargeError, RateLimitedError } from "../api/client";
import {
  bundleSelection,
  bundleUrl,
  checkBundle,
  listEvidence,
  type EvidenceItem,
} from "../api/custody";
import { downloader } from "../api/export";
import { Modal } from "../components/Modal";
import { describeCaseError } from "./errors";
import { BUNDLE_INTRO, BUNDLE_TOO_MANY, bundleSummary, itemName, sizeText } from "./evidenceText";
import { LoadError, Loading } from "./Feedback";

export interface BundleDialogProps {
  caseId: string;
  /** Tick only the files attached to this entity at first (the tab's `?entity=`). */
  entity: string | null;
  onClose: () => void;
  onStarted: () => void;
}

function describeBundleError(error: unknown): string {
  if (error instanceof RateLimitedError) {
    if (error.detail) return error.detail;
    const minutes = Math.ceil((error.retryAfterSeconds ?? 60) / 60);
    return `Too many exports. Try again in ${String(minutes)} minute${minutes === 1 ? "" : "s"}.`;
  }
  if (error instanceof ContentTooLargeError) {
    return error.detail ?? "This bundle would be too large. Choose fewer files.";
  }
  return describeCaseError(error);
}

export function BundleDialog({ caseId, entity, onClose, onStarted }: BundleDialogProps) {
  const [items, setItems] = useState<EvidenceItem[] | null>(null);
  // The files left out, so every file starts ticked (or every one attached to `entity`).
  const [unticked, setUnticked] = useState<ReadonlySet<string> | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    listEvidence(caseId, {}, { signal: controller.signal }).then(
      (rows) => {
        setItems(rows);
        setUnticked(
          new Set(
            entity === null ? [] : rows.filter((r) => r.entity_key !== entity).map((r) => r.id),
          ),
        );
        setLoadError(null);
      },
      (failure: unknown) => {
        if (!controller.signal.aborted) setLoadError(describeCaseError(failure));
      },
    );
    return () => {
      controller.abort();
    };
  }, [caseId, entity, attempt]);

  const left = unticked ?? new Set<string>();
  const all = items ?? [];
  const chosen = all.filter((item) => !left.has(item.id));
  const ids = all.map((item) => item.id);
  const selection = bundleSelection(ids, new Set(chosen.map((item) => item.id)));

  const toggle = (id: string, on: boolean) => {
    const next = new Set(left);
    if (on) next.delete(id);
    else next.add(id);
    setUnticked(next);
  };

  const submit = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (pending || selection === null || chosen.length === 0) return;
    setError(null);
    setPending(true);
    try {
      await checkBundle(caseId, selection);
    } catch (caught) {
      setPending(false);
      setError(describeBundleError(caught));
      return;
    }
    downloader.start(bundleUrl(caseId, selection));
    setPending(false);
    onStarted();
  };

  return (
    <Modal title="Download evidence bundle" description={BUNDLE_INTRO} onClose={onClose} wide>
      {loadError !== null && (
        <LoadError
          message={loadError}
          onRetry={() => {
            setAttempt((n) => n + 1);
          }}
        />
      )}
      {items === null && loadError === null && <Loading label="Loading the evidence…" />}
      {items !== null && (
        <form
          className="dialog__form"
          aria-label="Choose the files"
          aria-busy={pending}
          noValidate
          onSubmit={(event) => {
            void submit(event);
          }}
        >
          <fieldset className="choices bundle__files">
            <legend className="field__label">Files</legend>
            <div className="bundle__all">
              <button
                type="button"
                className="button button--small"
                onClick={() => {
                  setUnticked(new Set());
                }}
              >
                Choose all
              </button>
              <button
                type="button"
                className="button button--small"
                onClick={() => {
                  setUnticked(new Set(ids));
                }}
              >
                Choose none
              </button>
            </div>
            <ul className="bundle__list">
              {items.map((item) => (
                <li key={item.id}>
                  <label className="checkbox choice">
                    <input
                      type="checkbox"
                      checked={!left.has(item.id)}
                      onChange={(event) => {
                        toggle(item.id, event.target.checked);
                      }}
                    />
                    <span className="choice__text">
                      {itemName(item)}
                      <span className="field__hint">
                        {sizeText(item.size)} · SHA-256 {item.sha256.slice(0, 12)}…
                      </span>
                    </span>
                  </label>
                </li>
              ))}
            </ul>
          </fieldset>
          <p className="section__hint" role="status" aria-live="polite">
            {bundleSummary(chosen, items.length)}
          </p>
          {selection === null && (
            <p className="form-error" role="alert">
              {BUNDLE_TOO_MANY}
            </p>
          )}
          {error !== null && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          <div className="dialog__actions">
            <button type="button" className="button" onClick={onClose}>
              Cancel
            </button>
            <button
              type="submit"
              className="button button--primary"
              disabled={pending || selection === null || chosen.length === 0}
            >
              Download bundle
            </button>
          </div>
        </form>
      )}
    </Modal>
  );
}
