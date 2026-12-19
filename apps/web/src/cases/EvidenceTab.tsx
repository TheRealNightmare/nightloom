/**
 * The Evidence tab: the case's files (uploads and captured screenshots), each
 * with its SHA-256 and history, and the case's chain of custody.
 *
 * Every member reads, opens and checks evidence; editors and owners upload and
 * attach it (in an open case); owners remove it, with a reason, and download
 * evidence bundles (BundleDialog). `?entity=`
 * shows what is attached to one entity, and uploads made there attach to it.
 */
import { useEffect, useId, useState, type SubmitEvent } from "react";
import { Link, useSearchParams } from "react-router";

import {
  ACCEPTED_FILES,
  evidenceFileUrl,
  getEvidence,
  listCustody,
  listEvidence,
  MAX_UPLOAD_BYTES,
  removeEvidence,
  uploadEvidence,
  verifyCustody,
  verifyEvidence,
  type ChainCheck,
  type CustodyEvent,
  type EvidenceItem,
} from "../api/custody";
import { can } from "../api/cases";
import { Modal } from "../components/Modal";
import { formatTimestamp } from "../domain/format";
import { BundleDialog } from "./BundleDialog";
import { useCase } from "./caseContext";
import { entityChangesPath } from "./changesText";
import { describeCaseError } from "./errors";
import {
  BUNDLE_STARTED,
  chainText,
  CUSTODY_INTRO,
  custodyText,
  entityValue,
  EVIDENCE_INTRO,
  EVIDENCE_NONE,
  EVIDENCE_PARAM,
  itemName,
  sizeText,
  UPLOAD_HINT,
} from "./evidenceText";
import { LoadError, Loading } from "./Feedback";

function graphLink(caseId: string, key: string): string {
  return `/cases/${encodeURIComponent(caseId)}/graph?entity=${encodeURIComponent(key)}`;
}

function UploadForm({
  caseId,
  entity,
  onUploaded,
}: {
  caseId: string;
  entity: string | null;
  onUploaded: () => void;
}) {
  const fileId = useId();
  const descriptionId = useId();
  const attachId = useId();
  const [file, setFile] = useState<File | null>(null);
  const [description, setDescription] = useState("");
  const [attach, setAttach] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [inputKey, setInputKey] = useState(0);

  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (file === null) return;
    if (file.size > MAX_UPLOAD_BYTES) {
      setError("Files are kept up to 25 MB.");
      return;
    }
    setBusy(true);
    setError(null);
    uploadEvidence(caseId, file, {
      entityKey: entity !== null && attach ? entity : null,
      description: description.trim(),
    }).then(
      () => {
        setBusy(false);
        setFile(null);
        setDescription("");
        setInputKey((n) => n + 1);
        onUploaded();
      },
      (failure: unknown) => {
        setBusy(false);
        setError(describeCaseError(failure));
      },
    );
  };

  return (
    <form className="evidence-upload" aria-label="Keep a file as evidence" onSubmit={submit}>
      <div className="field">
        <label className="field__label" htmlFor={fileId}>
          File
        </label>
        <input
          key={inputKey}
          id={fileId}
          type="file"
          accept={ACCEPTED_FILES}
          onChange={(event) => {
            setFile(event.target.files?.[0] ?? null);
          }}
        />
        <p className="field__hint">{UPLOAD_HINT}</p>
      </div>
      <div className="field">
        <label className="field__label" htmlFor={descriptionId}>
          Description (optional)
        </label>
        <input
          id={descriptionId}
          className="field__input"
          maxLength={1000}
          value={description}
          onChange={(event) => {
            setDescription(event.target.value);
          }}
        />
      </div>
      {entity !== null && (
        <div className="evidence-upload__attach">
          <input
            id={attachId}
            type="checkbox"
            checked={attach}
            onChange={(event) => {
              setAttach(event.target.checked);
            }}
          />
          <label htmlFor={attachId}>Attach to {entityValue(entity)}</label>
        </div>
      )}
      {error !== null && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <div className="button-row">
        <button type="submit" className="button button--primary" disabled={busy || file === null}>
          {busy ? "Keeping…" : "Keep as evidence"}
        </button>
      </div>
    </form>
  );
}

function History({ caseId, item }: { caseId: string; item: EvidenceItem }) {
  const [events, setEvents] = useState<CustodyEvent[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    getEvidence(caseId, item.id, { signal: controller.signal }).then(
      (detail) => {
        setEvents(detail.events);
      },
      (failure: unknown) => {
        if (!controller.signal.aborted) setError(describeCaseError(failure));
      },
    );
    return () => {
      controller.abort();
    };
  }, [caseId, item.id]);
  if (error !== null) return <p className="form-error">{error}</p>;
  if (events === null) return <Loading label="Loading its history…" />;
  return (
    <ol className="custody" aria-label={`History of ${itemName(item)}`}>
      {events.map((event) => (
        <li key={event.id}>
          <span className="custody__when">{formatTimestamp(event.occurred_at)}</span>{" "}
          {custodyText(event)}
        </li>
      ))}
    </ol>
  );
}

function EvidenceRow({
  caseId,
  item,
  canRemove,
  onRemove,
  onChecked,
}: {
  caseId: string;
  item: EvidenceItem;
  canRemove: boolean;
  onRemove: () => void;
  onChecked: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [check, setCheck] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const name = itemName(item);
  const verify = () => {
    setError(null);
    verifyEvidence(caseId, item.id).then(
      (matches) => {
        setCheck(matches);
        onChecked();
      },
      (failure: unknown) => {
        setError(describeCaseError(failure));
      },
    );
  };
  return (
    <li className="evidence" aria-label={name}>
      <div className="evidence__head">
        <a
          className="evidence__name"
          href={evidenceFileUrl(caseId, item.id)}
          target="_blank"
          rel="noopener noreferrer"
        >
          {name}
        </a>
        <span className="evidence__kind">
          {item.kind === "screenshot" ? "Screenshot" : "Upload"}
        </span>
      </div>
      <p className="evidence__meta">
        {sizeText(item.size)} · added {formatTimestamp(item.added_at)}
        {item.added_by_name !== null ? ` by ${item.added_by_name}` : ""}
        {item.entity_key !== null && (
          <>
            {" · for "}
            <Link to={graphLink(caseId, item.entity_key)}>{entityValue(item.entity_key)}</Link>
          </>
        )}
      </p>
      {item.description !== null && <p className="evidence__description">{item.description}</p>}
      <p className="evidence__hash">
        SHA-256 <code title={item.sha256}>{item.sha256}</code>
      </p>
      {check !== null && (
        <p className={check ? "evidence__ok" : "form-error"} role="status">
          {check
            ? "The file still matches its SHA-256."
            : "The file no longer matches its SHA-256, or is missing."}
        </p>
      )}
      {error !== null && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <div className="button-row">
        <button type="button" className="button" onClick={verify}>
          Check the file
        </button>
        <button
          type="button"
          className="button"
          aria-expanded={open}
          onClick={() => {
            setOpen((value) => !value);
          }}
        >
          History
        </button>
        {canRemove && (
          <button
            type="button"
            className="link-button"
            aria-label={`Remove ${name}`}
            onClick={onRemove}
          >
            Remove
          </button>
        )}
      </div>
      {open && <History key={String(check)} caseId={caseId} item={item} />}
    </li>
  );
}

function RemoveDialog({
  caseId,
  item,
  onCancel,
  onRemoved,
}: {
  caseId: string;
  item: EvidenceItem;
  onCancel: () => void;
  onRemoved: () => void;
}) {
  const reasonId = useId();
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const name = itemName(item);
  const submit = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    removeEvidence(caseId, item.id, reason.trim()).then(onRemoved, (failure: unknown) => {
      setBusy(false);
      setError(describeCaseError(failure));
    });
  };
  return (
    <Modal
      title={`Remove ${name}?`}
      description="The file is deleted. Its record and history stay in the custody log, with your reason."
      onClose={onCancel}
    >
      <form className="dialog__form" aria-label={`Remove ${name}`} onSubmit={submit}>
        <div className="field">
          <label className="field__label" htmlFor={reasonId}>
            Reason
          </label>
          <input
            id={reasonId}
            className="field__input"
            required
            maxLength={500}
            value={reason}
            onChange={(event) => {
              setReason(event.target.value);
            }}
          />
        </div>
        {error !== null && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
        <div className="dialog__actions">
          <button type="button" className="button" onClick={onCancel}>
            Keep it
          </button>
          <button
            type="submit"
            className="button button--danger"
            disabled={busy || reason.trim() === ""}
          >
            Remove
          </button>
        </div>
      </form>
    </Modal>
  );
}

function CustodyLog({ caseId, version }: { caseId: string; version: number }) {
  const titleId = useId();
  const [pages, setPages] = useState<{ version: number; events: CustodyEvent[] } | null>(null);
  const [more, setMore] = useState(true);
  const [check, setCheck] = useState<ChainCheck | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    listCustody(caseId, null, { signal: controller.signal }).then(
      (events) => {
        setPages({ version, events });
        setMore(events.length === 50);
      },
      (failure: unknown) => {
        if (!controller.signal.aborted) setError(describeCaseError(failure));
      },
    );
    return () => {
      controller.abort();
    };
  }, [caseId, version]);
  const events = pages?.events ?? null;
  const older = () => {
    const last = events?.at(-1);
    if (last === undefined) return;
    listCustody(caseId, last.id).then(
      (next) => {
        setPages((current) =>
          current === null ? current : { ...current, events: [...current.events, ...next] },
        );
        setMore(next.length === 50);
      },
      (failure: unknown) => {
        setError(describeCaseError(failure));
      },
    );
  };
  const verify = () => {
    verifyCustody(caseId).then(setCheck, (failure: unknown) => {
      setError(describeCaseError(failure));
    });
  };
  return (
    <section className="section" aria-labelledby={titleId}>
      <h2 id={titleId} className="section__title">
        Chain of custody
      </h2>
      <p className="section__hint">{CUSTODY_INTRO}</p>
      <div className="button-row">
        <button type="button" className="button" onClick={verify}>
          Check the chain
        </button>
      </div>
      {check !== null && (
        <p className={check.ok ? "evidence__ok" : "form-error"} role="status">
          {chainText(check)}
        </p>
      )}
      {error !== null && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      {events === null ? (
        error === null && <Loading label="Loading the custody log…" />
      ) : events.length === 0 ? (
        <p className="section__hint">Nothing has happened to the case's evidence yet.</p>
      ) : (
        <ol className="custody" aria-label="Custody log">
          {events.map((event) => (
            <li key={event.id}>
              <span className="custody__when">{formatTimestamp(event.occurred_at)}</span>{" "}
              <span className="custody__file">{event.evidence_label}:</span> {custodyText(event)}{" "}
              <span className="custody__id">#{event.id}</span>
            </li>
          ))}
        </ol>
      )}
      {events !== null && more && (
        <button type="button" className="link-button" onClick={older}>
          Older events
        </button>
      )}
    </section>
  );
}

export function EvidenceTab() {
  const { case: current } = useCase();
  const caseId = current.id;
  const titleId = useId();
  const [params] = useSearchParams();
  const entity = params.get(EVIDENCE_PARAM);
  const [items, setItems] = useState<{ key: string; rows: EvidenceItem[] } | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [version, setVersion] = useState(0);
  const [removing, setRemoving] = useState<EvidenceItem | null>(null);
  const [bundling, setBundling] = useState(false);
  const [bundleStarted, setBundleStarted] = useState(false);
  const requestKey = `${entity ?? ""}#${String(version)}`;
  const canEdit = can(current.my_role, "edit") && current.status === "open";
  const canRemove = can(current.my_role, "manage");

  useEffect(() => {
    const controller = new AbortController();
    listEvidence(caseId, entity === null ? {} : { entity }, { signal: controller.signal }).then(
      (rows) => {
        setItems({ key: requestKey, rows });
        setLoadError(null);
      },
      (failure: unknown) => {
        if (!controller.signal.aborted) setLoadError(describeCaseError(failure));
      },
    );
    return () => {
      controller.abort();
    };
  }, [caseId, entity, requestKey]);

  const refresh = () => {
    setVersion((n) => n + 1);
  };
  const rows = items?.rows ?? null;

  return (
    <>
      <section className="section" aria-labelledby={titleId}>
        <h2 id={titleId} className="section__title">
          Evidence
        </h2>
        <p className="section__hint">{EVIDENCE_INTRO}</p>
        {canRemove && rows !== null && rows.length > 0 && (
          <div className="evidence__bundle">
            <button
              type="button"
              className="button"
              onClick={() => {
                setBundling(true);
              }}
            >
              Download evidence bundle…
            </button>
            {bundleStarted && (
              <p className="section__hint" role="status">
                {BUNDLE_STARTED}
              </p>
            )}
          </div>
        )}
        {entity !== null && (
          <p className="evidence__filter">
            Evidence for <Link to={graphLink(caseId, entity)}>{entityValue(entity)}</Link> ·{" "}
            <Link to={`/cases/${encodeURIComponent(caseId)}/evidence`}>Show all evidence</Link> ·{" "}
            <Link to={entityChangesPath(caseId, entity)}>Its changes</Link>
          </p>
        )}
        {canEdit && <UploadForm caseId={caseId} entity={entity} onUploaded={refresh} />}
        {loadError !== null && <LoadError message={loadError} onRetry={refresh} />}
        {rows === null && loadError === null && <Loading label="Loading the evidence…" />}
        {rows !== null && rows.length === 0 && <p className="section__hint">{EVIDENCE_NONE}</p>}
        {rows !== null && rows.length > 0 && (
          <ul className="evidence-list" aria-label="Evidence">
            {rows.map((item) => (
              <EvidenceRow
                key={item.id}
                caseId={caseId}
                item={item}
                canRemove={canRemove}
                onRemove={() => {
                  setRemoving(item);
                }}
                onChecked={() => {
                  setVersion((n) => n + 1);
                }}
              />
            ))}
          </ul>
        )}
      </section>
      <CustodyLog caseId={caseId} version={version} />
      {bundling && (
        <BundleDialog
          caseId={caseId}
          entity={entity}
          onClose={() => {
            setBundling(false);
          }}
          onStarted={() => {
            setBundling(false);
            setBundleStarted(true);
            // The export's custody events are written before the download starts.
            window.setTimeout(refresh, 1500);
          }}
        />
      )}
      {removing !== null && (
        <RemoveDialog
          caseId={caseId}
          item={removing}
          onCancel={() => {
            setRemoving(null);
          }}
          onRemoved={() => {
            setRemoving(null);
            refresh();
          }}
        />
      )}
    </>
  );
}
