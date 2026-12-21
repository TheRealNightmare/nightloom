/**
 * "Import a STIX bundle": choose the file, see what it holds and what was left
 * out, tick what goes into the graph. The API keeps what it read; adding sends
 * only the ticked keys, and the API adds those entities and the relationships
 * the bundle holds between them, in one go.
 */
import { useId, useState, type SubmitEvent } from "react";

import {
  applyStixImport,
  MAX_BUNDLE_BYTES,
  relationshipsBetween,
  uploadStixBundle,
  type ImportEntity,
  type StixImport,
} from "../../api/stixImports";
import { Modal } from "../../components/Modal";
import { ENTITY_TYPE_INFO } from "../../domain/entities";
import { describeCaseError } from "../errors";
import {
  addLabel,
  foundText,
  IMPORT_INTRO,
  IMPORT_RATING,
  IMPORT_TITLE,
  importedText,
  leftOutText,
} from "./importText";

interface ImportDialogProps {
  caseId: string;
  /** Keys of the entities the case has already. */
  knownKeys: ReadonlySet<string>;
  onCancel: () => void;
  /** After adding: the import as the API returned it, what to tell the member, the keys added. */
  onImported: (stixImport: StixImport, message: string, keys: ReadonlySet<string>) => void;
}

function EntityRow({
  entity,
  known,
  checked,
  onToggle,
}: {
  entity: ImportEntity;
  known: boolean;
  checked: boolean;
  onToggle: () => void;
}) {
  const id = useId();
  const info = ENTITY_TYPE_INFO[entity.type];
  const extra = [
    known ? "already in the case" : null,
    entity.person ? "person-related" : null,
    `rated ${entity.admiralty}`,
  ].filter((part) => part !== null);
  return (
    <li className="extract__finding">
      <input id={id} type="checkbox" checked={checked} onChange={onToggle} />
      <label htmlFor={id} className="extract__label">
        <span className="extract__type" style={{ color: info.color }}>
          {info.label}
        </span>{" "}
        <span className="extract__value">{entity.value}</span>
        <span className="extract__extra"> · {extra.join(" · ")}</span>
      </label>
    </li>
  );
}

export function ImportDialog({ caseId, knownKeys, onCancel, onImported }: ImportDialogProps) {
  const fileId = useId();
  const hintId = useId();
  const [file, setFile] = useState<File | null>(null);
  const [stixImport, setStixImport] = useState<StixImport | null>(null);
  const [unticked, setUnticked] = useState<ReadonlySet<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const read = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (file === null) return;
    if (file.size > MAX_BUNDLE_BYTES) {
      setError("A STIX bundle to import can be at most 10 MB.");
      return;
    }
    setBusy(true);
    setError(null);
    uploadStixBundle(caseId, file).then(
      (read) => {
        setBusy(false);
        setUnticked(new Set());
        setStixImport(read);
      },
      (failure: unknown) => {
        setBusy(false);
        setError(describeCaseError(failure));
      },
    );
  };

  const entities = stixImport?.entities ?? [];
  const chosen = new Set(entities.filter((e) => !unticked.has(e.key)).map((e) => e.key));
  const links = stixImport === null ? [] : relationshipsBetween(stixImport, chosen);

  const add = () => {
    if (stixImport === null || chosen.size === 0) return;
    setBusy(true);
    setError(null);
    applyStixImport(caseId, stixImport.id, [...chosen]).then(
      (applied) => {
        setBusy(false);
        onImported(applied, importedText(applied), chosen);
      },
      (failure: unknown) => {
        setBusy(false);
        setError(describeCaseError(failure));
      },
    );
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
    <Modal title={IMPORT_TITLE} description={IMPORT_INTRO} onClose={onCancel} wide>
      {stixImport === null ? (
        <form className="dialog__form" aria-label={IMPORT_TITLE} onSubmit={read}>
          <div className="field">
            <label className="field__label" htmlFor={fileId}>
              STIX bundle
            </label>
            <input
              id={fileId}
              type="file"
              className="import__file"
              accept=".json,application/json,application/stix+json"
              aria-describedby={hintId}
              onChange={(event) => {
                setFile(event.target.files?.[0] ?? null);
                setError(null);
              }}
            />
            <p className="field__hint" id={hintId}>
              A .json file of at most 10 MB.
            </p>
          </div>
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
              disabled={busy || file === null}
            >
              {busy ? "Reading…" : "Read the bundle"}
            </button>
          </div>
        </form>
      ) : (
        <div className="extract">
          <p className="extract__summary" role="status">
            {foundText(stixImport)}
          </p>
          {leftOutText(stixImport.summary).map((line) => (
            <p key={line} className="field__hint">
              {line}
            </p>
          ))}
          {entities.length > 0 && (
            <>
              <p className="field__hint">{IMPORT_RATING}</p>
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
                    setUnticked(new Set(entities.map((e) => e.key)));
                  }}
                >
                  Choose none
                </button>
              </div>
              <ul className="extract__findings" aria-label="In the bundle">
                {entities.map((entity) => (
                  <EntityRow
                    key={entity.key}
                    entity={entity}
                    known={knownKeys.has(entity.key)}
                    checked={!unticked.has(entity.key)}
                    onToggle={() => {
                      toggle(entity.key);
                    }}
                  />
                ))}
              </ul>
            </>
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
                setStixImport(null);
                setError(null);
              }}
            >
              Choose another file
            </button>
            <button
              type="button"
              className="button button--primary"
              disabled={busy || chosen.size === 0}
              onClick={add}
            >
              {busy ? "Adding…" : addLabel(chosen.size, links.length)}
            </button>
          </div>
        </div>
      )}
    </Modal>
  );
}
