import { useEffect, useId, useState, type SubmitEvent } from "react";

import { RequestAbortedError } from "../api/client";
import {
  approveShuttle,
  describeIndexError,
  getShuttlesOverview,
  installDockerfile,
  refreshShuttleIndex,
  revokeShuttle,
  uploadShuttleIndex,
  type InstalledShuttle,
  type ListedShuttle,
  type ShuttlesOverview,
} from "../api/shuttleRegistry";
import { useDocumentTitle } from "../app/documentTitle";
import { LoadError, Loading } from "../cases/Feedback";
import { Modal } from "../components/Modal";
import { formatTimestamp } from "../domain/format";
import { APP_VERSION } from "../version";
import { describeAdminError } from "./errors";

const REASON_MIN_LENGTH = 10;
// The index is checked again every few seconds while the worker reads it.
const FETCHING_POLL_MS = 3000;

/** "Enabled", "Off", or "Off: enabled for 1.0.0 before the upgrade". */
function stateText(row: InstalledShuttle): string {
  if (row.usable) return "Enabled";
  if (row.approval !== null)
    return `Off: enabled for ${row.approval.version}, now ${row.package_version ?? "?"}`;
  return "Off";
}

/** How an index entry compares with what is installed. */
function listedState(entry: ListedShuttle): string {
  if (entry.installed_version === null) return "Not installed";
  if (entry.installed_version === entry.version) return `Installed (${entry.version})`;
  return `Installed ${entry.installed_version}; the index lists ${entry.version}`;
}

/** /admin/shuttles: third-party Shuttles, enabling them, and the community index. */
export function ShuttlesPage() {
  useDocumentTitle("Shuttles", "Admin");
  const id = useId();
  const [info, setInfo] = useState<ShuttlesOverview | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [enabling, setEnabling] = useState<InstalledShuttle | null>(null);
  const [reason, setReason] = useState("");
  const [turningOff, setTurningOff] = useState<InstalledShuttle | null>(null);
  // Bumped to load again (after "Try again", and while the index is fetched).
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    getShuttlesOverview({ signal: controller.signal }).then(
      (loaded) => {
        setInfo(loaded);
        setLoadError(null);
      },
      (caught: unknown) => {
        if (!(caught instanceof RequestAbortedError)) setLoadError(describeAdminError(caught));
      },
    );
    return () => {
      controller.abort();
    };
  }, [attempt]);

  const fetching = info?.index.status === "fetching";
  useEffect(() => {
    if (!fetching) return undefined;
    const timer = window.setTimeout(() => {
      setAttempt((n) => n + 1);
    }, FETCHING_POLL_MS);
    return () => {
      window.clearTimeout(timer);
    };
  }, [fetching, info]);

  const act = async (run: () => Promise<ShuttlesOverview | null>, done: string) => {
    setBusy(true);
    setError(null);
    setNotice(null);
    try {
      const next = await run();
      if (next === null) setAttempt((n) => n + 1);
      else setInfo(next);
      setNotice(done);
    } catch (caught) {
      setError(describeAdminError(caught));
    } finally {
      setBusy(false);
    }
  };

  const enable = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (enabling === null || reason.trim().length < REASON_MIN_LENGTH) return;
    const name = enabling.shuttle.name;
    setEnabling(null);
    void act(() => approveShuttle(name, reason.trim()), `${name} is enabled.`);
  };

  const thirdParty = info?.installed.filter((row) => !row.built_in) ?? [];
  const builtIn = info?.installed.filter((row) => row.built_in) ?? [];
  const index = info?.index ?? null;

  return (
    <main className="page">
      <div className="page__header">
        <h1 className="page__title">Shuttles</h1>
      </div>
      <p className="section__hint">
        Built-in Shuttles always run. A Shuttle from any other package stays off, as if it were not
        installed, until an admin enables it here; upgrading its package turns it off again until it
        is enabled for the new version.
      </p>
      {notice !== null && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
      {info === null && loadError !== null ? (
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
      {info === null && loadError === null && <Loading label="Loading Shuttles…" />}

      {info !== null && (
        <section className="section" aria-labelledby={`${id}-installed`}>
          <h2 className="section__title" id={`${id}-installed`}>
            Third-party Shuttles installed
          </h2>
          {thirdParty.length === 0 ? (
            <p className="table__muted">
              None. Install one from the index below, then enable it here.
            </p>
          ) : (
            <div className="table-scroll">
              <table className="table" aria-label="Third-party Shuttles">
                <thead>
                  <tr>
                    <th scope="col">Shuttle</th>
                    <th scope="col">Package</th>
                    <th scope="col">Mode</th>
                    <th scope="col">State</th>
                    <th scope="col">
                      <span className="visually-hidden">Actions</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {thirdParty.map((row) => (
                    <tr key={row.shuttle.name}>
                      <td>
                        <strong>{row.shuttle.title}</strong> <code>{row.shuttle.name}</code>
                        <div className="table__muted">{row.shuttle.description}</div>
                      </td>
                      <td>
                        <code>
                          {row.package}=={row.package_version}
                        </code>
                      </td>
                      <td>
                        <span className="mode-badge">{row.shuttle.mode}</span>
                      </td>
                      <td>
                        {stateText(row)}
                        {row.usable && row.approval !== null && (
                          <div className="table__muted" title={row.approval.reason}>
                            by {row.approval.approved_by ?? "a removed account"},{" "}
                            {formatTimestamp(row.approval.approved_at)}
                          </div>
                        )}
                      </td>
                      <td className="table__actions">
                        {row.usable ? (
                          <button
                            type="button"
                            className="button button--ghost button--small"
                            aria-label={`Turn off ${row.shuttle.name}`}
                            disabled={busy}
                            onClick={() => {
                              setTurningOff(row);
                            }}
                          >
                            Turn off
                          </button>
                        ) : (
                          <button
                            type="button"
                            className="button button--small"
                            aria-label={`Enable ${row.shuttle.name}`}
                            disabled={busy}
                            onClick={() => {
                              setReason("");
                              setEnabling(row);
                            }}
                          >
                            Enable
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <details className="section__hint">
            <summary>{builtIn.length} built-in Shuttles</summary>
            {builtIn.map((row) => row.shuttle.name).join(", ")}
          </details>
        </section>
      )}

      {index !== null && (
        <section className="section" aria-labelledby={`${id}-index`}>
          <h2 className="section__title" id={`${id}-index`}>
            Community index
          </h2>
          <p className="table__muted" data-testid="index-status">
            {index.status === null && "Not read yet."}
            {index.status === "fetching" && "Reading the index…"}
            {index.status === "ok" &&
              `${String(index.entries.length)} listed · read ${
                index.source === "uploaded" ? "from an uploaded file" : "from the registry"
              }${index.updated_at === null ? "" : ` ${formatTimestamp(index.updated_at)}`}`}
            {index.status === "failed" &&
              `The last read failed: ${describeIndexError(index.error)}.${
                index.entries.length > 0 ? " The list below is from before." : ""
              }`}
          </p>
          <p className="section__hint">
            Authors list their own packages; Nightloom does not review or sign them. Read a
            Shuttle&apos;s code before you install it.
          </p>
          <div className="button-row">
            {index.fetch_enabled && (
              <button
                type="button"
                className="button"
                disabled={busy || fetching}
                onClick={() => {
                  void act(refreshShuttleIndex, "The worker is reading the index.");
                }}
              >
                Refresh
              </button>
            )}
            <label className="button button--ghost registry-upload">
              Upload index.json
              <input
                type="file"
                accept="application/json,.json"
                className="visually-hidden"
                disabled={busy}
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  event.target.value = "";
                  if (file !== undefined)
                    void act(() => uploadShuttleIndex(file), "Index uploaded.");
                }}
              />
            </label>
          </div>
          {index.entries.length > 0 && (
            <ul className="registry-list" aria-label="Listed Shuttles">
              {index.entries.map((entry) => (
                <li key={entry.name} className="registry-list__item">
                  <div>
                    <strong>{entry.name}</strong> <span className="mode-badge">{entry.mode}</span>{" "}
                    <span className="table__muted">{listedState(entry)}</span>
                  </div>
                  <p>{entry.summary}</p>
                  <p className="table__muted">
                    {entry.author} · {entry.license} · takes {entry.accepts.join(", ")}
                    {entry.network ? " · uses the network" : ""} ·{" "}
                    <a href={entry.homepage} target="_blank" rel="noopener noreferrer">
                      code
                    </a>
                  </p>
                  {entry.installed_version !== entry.version && (
                    <details>
                      <summary>How to install</summary>
                      <p className="section__hint">
                        Build a backend image with it added, as <code>Dockerfile.shuttles</code>:
                      </p>
                      <pre className="event-details__json">
                        {installDockerfile(entry, APP_VERSION)}
                      </pre>
                      <p className="section__hint">
                        Then{" "}
                        <code>
                          docker build -f Dockerfile.shuttles -t nightloom-backend-shuttles:
                          {APP_VERSION} .
                        </code>
                        , set <code>NIGHTLOOM_BACKEND_IMAGE=nightloom-backend-shuttles</code> in{" "}
                        <code>.env</code>, restart, and enable it above.
                      </p>
                    </details>
                  )}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {enabling !== null && (
        <Modal
          title={`Enable ${enabling.shuttle.title}?`}
          description={`${enabling.package ?? ""}==${enabling.package_version ?? ""} will run for every case that may use a ${enabling.shuttle.mode} Shuttle. The reason is kept in the audit log.`}
          onClose={() => {
            setEnabling(null);
          }}
        >
          <form noValidate onSubmit={enable}>
            <div className="field">
              <label className="field__label" htmlFor={`${id}-reason`}>
                Why do you trust it?
              </label>
              <textarea
                id={`${id}-reason`}
                className="field__textarea"
                value={reason}
                maxLength={500}
                rows={3}
                placeholder="Read its code; it only queries example.org."
                onChange={(event) => {
                  setReason(event.target.value);
                }}
              />
              <p className="field__hint">At least {REASON_MIN_LENGTH} characters.</p>
            </div>
            <div className="dialog__actions">
              <button
                type="button"
                className="button"
                onClick={() => {
                  setEnabling(null);
                }}
              >
                Cancel
              </button>
              <button
                type="submit"
                className="button button--primary"
                disabled={reason.trim().length < REASON_MIN_LENGTH}
              >
                Enable
              </button>
            </div>
          </form>
        </Modal>
      )}
      {turningOff !== null && (
        <Modal
          title={`Turn off ${turningOff.shuttle.title}?`}
          description="New jobs, profile runs and scheduled runs will not use it. Jobs already running finish."
          onClose={() => {
            setTurningOff(null);
          }}
        >
          <div className="dialog__actions">
            <button
              type="button"
              className="button"
              onClick={() => {
                setTurningOff(null);
              }}
            >
              Cancel
            </button>
            <button
              type="button"
              className="button button--danger"
              onClick={() => {
                const name = turningOff.shuttle.name;
                setTurningOff(null);
                void act(async () => {
                  await revokeShuttle(name);
                  return null;
                }, `${name} is off.`);
              }}
            >
              Turn off
            </button>
          </div>
        </Modal>
      )}
    </main>
  );
}
