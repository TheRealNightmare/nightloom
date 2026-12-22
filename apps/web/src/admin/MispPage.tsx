import { useEffect, useId, useState, type SubmitEvent } from "react";

import { RequestAbortedError } from "../api/client";
import {
  addMispServer,
  deleteMispServer,
  listMispServers,
  testMispServer,
  updateMispServer,
  type MispServer,
  type MispServerList,
} from "../api/misp";
import { useDocumentTitle } from "../app/documentTitle";
import { LoadError, Loading } from "../cases/Feedback";
import { NOT_READY, SERVERS_HINT, serverState, TLS_HINT } from "../cases/mispText";
import { RelativeTime } from "../cases/RelativeTime";
import { Modal } from "../components/Modal";
import { describeAdminError } from "./errors";

/** How often the list is read again while a server is being tested. */
const POLL_MS = 2000;

/** /admin/misp: the MISP servers case owners can push to. */
export function MispPage() {
  useDocumentTitle("MISP", "Admin");
  const id = useId();
  const [list, setList] = useState<MispServerList | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [apiKey, setApiKey] = useState("");
  const [verifyTls, setVerifyTls] = useState(true);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [rekeying, setRekeying] = useState<MispServer | null>(null);
  const [newKey, setNewKey] = useState("");
  const [deleting, setDeleting] = useState<MispServer | null>(null);

  const testing = list?.items.some((item) => item.test_status === "testing") ?? false;

  useEffect(() => {
    const controller = new AbortController();
    listMispServers({ signal: controller.signal }).then(
      (loaded) => {
        setList(loaded);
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

  useEffect(() => {
    if (!testing) return;
    const timer = window.setTimeout(() => {
      setAttempt((n) => n + 1);
    }, POLL_MS);
    return () => {
      window.clearTimeout(timer);
    };
  }, [testing, list]);

  const replace = (next: MispServer) => {
    setList((current) =>
      current === null
        ? current
        : { ...current, items: current.items.map((item) => (item.id === next.id ? next : item)) },
    );
  };

  const act = async (work: () => Promise<void>) => {
    setError(null);
    setNotice(null);
    try {
      await work();
    } catch (caught) {
      setError(describeAdminError(caught));
    }
  };

  const add = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (pending) return;
    if (name.trim() === "" || url.trim() === "" || apiKey.trim() === "") {
      setError("Give a name, the server's address and an API key.");
      return;
    }
    setPending(true);
    await act(async () => {
      const created = await addMispServer({ name, url, api_key: apiKey, verify_tls: verifyTls });
      setList((current) =>
        current === null
          ? current
          : {
              ...current,
              items: [...current.items, created].sort((a, b) => a.name.localeCompare(b.name)),
            },
      );
      setName("");
      setUrl("");
      setApiKey("");
      setVerifyTls(true);
      setNotice(`Connected ${created.name}. Testing it now.`);
    });
    setPending(false);
  };

  return (
    <main className="page">
      <div className="page__header">
        <h1 className="page__title">MISP servers</h1>
      </div>
      <p className="section__hint">{SERVERS_HINT}</p>
      {list !== null && !list.ready && (
        <p className="notice" role="status">
          {NOT_READY}
        </p>
      )}
      {list !== null && list.ready && (
        <form
          noValidate
          className="webhook__add"
          aria-label="Connect a MISP server"
          onSubmit={(event) => {
            void add(event);
          }}
        >
          <div className="field">
            <label className="field__label" htmlFor={`${id}-name`}>
              Name
            </label>
            <input
              id={`${id}-name`}
              className="field__input"
              value={name}
              maxLength={60}
              placeholder="Team MISP"
              autoComplete="off"
              onChange={(event) => {
                setName(event.target.value);
              }}
            />
          </div>
          <div className="field">
            <label className="field__label" htmlFor={`${id}-url`}>
              Address
            </label>
            <input
              id={`${id}-url`}
              className="field__input"
              type="url"
              value={url}
              placeholder="https://misp.example.org"
              autoComplete="off"
              spellCheck={false}
              onChange={(event) => {
                setUrl(event.target.value);
              }}
            />
          </div>
          <div className="field">
            <label className="field__label" htmlFor={`${id}-key`}>
              API key
            </label>
            <input
              id={`${id}-key`}
              className="field__input"
              type="password"
              value={apiKey}
              autoComplete="off"
              spellCheck={false}
              onChange={(event) => {
                setApiKey(event.target.value);
              }}
            />
          </div>
          <label className="checkbox">
            <input
              type="checkbox"
              checked={verifyTls}
              aria-describedby={`${id}-tls`}
              onChange={(event) => {
                setVerifyTls(event.target.checked);
              }}
            />
            <span>Check the server's certificate</span>
          </label>
          <p className="field__hint" id={`${id}-tls`}>
            {TLS_HINT}
          </p>
          <div className="button-row">
            <button type="submit" className="button" disabled={pending}>
              {pending ? "Connecting…" : "Connect server"}
            </button>
          </div>
        </form>
      )}
      {notice !== null && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
      <div className="form-error" role="alert">
        {error}
      </div>
      {list === null && loadError !== null && (
        <LoadError
          message={loadError}
          onRetry={() => {
            setLoadError(null);
            setAttempt((n) => n + 1);
          }}
        />
      )}
      {list === null && loadError === null && <Loading label="Loading MISP servers…" />}
      {list !== null && list.items.length === 0 && (
        <p className="table__muted">No MISP server is connected.</p>
      )}
      {list !== null && list.items.length > 0 && (
        <ul className="verification__list" aria-label="MISP servers">
          {list.items.map((item) => (
            <li key={item.id} className="verification" aria-label={item.name}>
              <div className="verification__head">
                <strong className="verification__domain">{item.name}</strong>
                <span
                  className="job-status"
                  data-status={
                    item.test_status === "ok"
                      ? "succeeded"
                      : item.test_status === "failed"
                        ? "failed"
                        : "running"
                  }
                >
                  {serverState(item)}
                </span>
              </div>
              <p className="job__meta">
                <code>{item.url}</code> · key {item.key_hint}
                {item.verify_tls ? "" : " · certificate not checked"}
                {item.tested_at !== null && (
                  <>
                    {" "}
                    · tested <RelativeTime iso={item.tested_at} />
                  </>
                )}
              </p>
              <div className="button-row">
                <button
                  type="button"
                  className="button button--small"
                  aria-label={`Test ${item.name}`}
                  disabled={item.test_status === "testing"}
                  onClick={() => {
                    void act(async () => {
                      replace(await testMispServer(item.id));
                    });
                  }}
                >
                  Test
                </button>
                <button
                  type="button"
                  className="button button--ghost button--small"
                  aria-label={`${item.verify_tls ? "Stop checking" : "Check"} the certificate of ${item.name}`}
                  onClick={() => {
                    void act(async () => {
                      replace(await updateMispServer(item.id, { verify_tls: !item.verify_tls }));
                    });
                  }}
                >
                  {item.verify_tls ? "Don't check certificate" : "Check certificate"}
                </button>
                <button
                  type="button"
                  className="button button--ghost button--small"
                  aria-label={`New key for ${item.name}`}
                  onClick={() => {
                    setNewKey("");
                    setRekeying(item);
                  }}
                >
                  New key
                </button>
                <button
                  type="button"
                  className="button button--ghost button--small"
                  aria-label={`Remove ${item.name}`}
                  onClick={() => {
                    setDeleting(item);
                  }}
                >
                  Remove
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {rekeying !== null && (
        <Modal
          title={`New key for ${rekeying.name}`}
          onClose={() => {
            setRekeying(null);
          }}
        >
          <form
            noValidate
            onSubmit={(event) => {
              event.preventDefault();
              const server = rekeying;
              if (newKey.trim() === "") return;
              setRekeying(null);
              void act(async () => {
                replace(await updateMispServer(server.id, { api_key: newKey }));
                setNotice(`Replaced the key of ${server.name}. Testing it now.`);
              });
            }}
          >
            <div className="field">
              <label className="field__label" htmlFor={`${id}-new-key`}>
                API key
              </label>
              <input
                id={`${id}-new-key`}
                className="field__input"
                type="password"
                value={newKey}
                autoComplete="off"
                spellCheck={false}
                onChange={(event) => {
                  setNewKey(event.target.value);
                }}
              />
            </div>
            <div className="dialog__actions">
              <button
                type="button"
                className="button"
                onClick={() => {
                  setRekeying(null);
                }}
              >
                Cancel
              </button>
              <button type="submit" className="button button--primary">
                Replace key
              </button>
            </div>
          </form>
        </Modal>
      )}
      {deleting !== null && (
        <Modal
          title={`Remove ${deleting.name}?`}
          onClose={() => {
            setDeleting(null);
          }}
        >
          <p>
            Its key is deleted and case owners can no longer push to it. Events already pushed stay
            in MISP.
          </p>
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
                const server = deleting;
                setDeleting(null);
                void act(async () => {
                  await deleteMispServer(server.id);
                  setList((current) =>
                    current === null
                      ? current
                      : { ...current, items: current.items.filter((row) => row.id !== server.id) },
                  );
                  setNotice(`Removed ${server.name}.`);
                });
              }}
            >
              Remove
            </button>
          </div>
        </Modal>
      )}
    </main>
  );
}
