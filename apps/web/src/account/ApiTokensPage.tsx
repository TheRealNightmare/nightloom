import { useEffect, useId, useState } from "react";

import {
  createApiToken,
  deleteApiToken,
  listApiTokens,
  type ApiToken,
  type ApiTokenList,
} from "../api/apiTokens";
import { RequestAbortedError } from "../api/client";
import { useDocumentTitle } from "../app/documentTitle";
import { describeCaseError } from "../cases/errors";
import { LoadError, Loading } from "../cases/Feedback";
import { RelativeTime } from "../cases/RelativeTime";
import { CopyButton } from "../cases/VerifiedDomains";
import { EXTENSION_HINT, NO_TOKENS, TOKEN_ONCE } from "./tokenText";

import "../styles/comments.css";

function TokenRow({ token, onDeleted }: { token: ApiToken; onDeleted: (id: string) => void }) {
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const remove = async () => {
    setError(null);
    try {
      await deleteApiToken(token.id);
      onDeleted(token.id);
    } catch (caught: unknown) {
      setConfirming(false);
      setError(describeCaseError(caught));
    }
  };
  return (
    <tr>
      <th scope="row">{token.name}</th>
      <td>
        <code>{token.prefix}…</code>
      </td>
      <td>
        <RelativeTime iso={token.created_at} />
      </td>
      <td>
        <RelativeTime iso={token.expires_at} />
      </td>
      <td>{token.last_used_at === null ? "Never" : <RelativeTime iso={token.last_used_at} />}</td>
      <td>
        {confirming ? (
          <span className="comment__actions">
            <button
              type="button"
              className="link-button link-button--danger"
              onClick={() => void remove()}
            >
              Delete {token.name}
            </button>
            <button
              type="button"
              className="link-button"
              onClick={() => {
                setConfirming(false);
              }}
            >
              Keep
            </button>
          </span>
        ) : (
          <button
            type="button"
            className="link-button"
            aria-label={`Delete ${token.name}`}
            onClick={() => {
              setConfirming(true);
            }}
          >
            Delete
          </button>
        )}
        {error !== null && (
          <p className="form-error" role="alert">
            {error}
          </p>
        )}
      </td>
    </tr>
  );
}

/** Your API tokens: create one for the browser extension, see when each was used, delete them. */
export function ApiTokensPage() {
  useDocumentTitle("API tokens");
  const nameId = useId();
  const daysId = useId();
  const [list, setList] = useState<ApiTokenList | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [name, setName] = useState("Browser extension");
  const [days, setDays] = useState(90);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [created, setCreated] = useState<{ token: string; name: string } | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    listApiTokens({ signal: controller.signal }).then(
      (value) => {
        setList(value);
        setLoadError(null);
      },
      (caught: unknown) => {
        if (!(caught instanceof RequestAbortedError)) setLoadError(describeCaseError(caught));
      },
    );
    return () => {
      controller.abort();
    };
  }, [attempt]);

  const create = async () => {
    if (busy || name.trim().length === 0) return;
    setBusy(true);
    setError(null);
    try {
      const made = await createApiToken(name.trim(), days);
      setCreated({ token: made.token, name: made.item.name });
      setList((previous) =>
        previous === null ? previous : { ...previous, items: [made.item, ...previous.items] },
      );
    } catch (caught: unknown) {
      setError(describeCaseError(caught));
    } finally {
      setBusy(false);
    }
  };

  const full = list !== null && list.items.length >= list.max_tokens;
  return (
    <main className="page">
      <div className="page__header">
        <h1 className="page__title">API tokens</h1>
      </div>
      <p className="section__hint">{EXTENSION_HINT}</p>
      {created !== null && (
        <div className="notice token-created" role="status">
          <p>
            <strong>Your token “{created.name}”.</strong> {TOKEN_ONCE}
          </p>
          <p className="token-secret">
            <code>{created.token}</code> <CopyButton text={created.token} label="Copy token" />
          </p>
          <button
            type="button"
            className="button button--small"
            onClick={() => {
              setCreated(null);
            }}
          >
            Done
          </button>
        </div>
      )}
      {list === null && loadError !== null && (
        <LoadError
          message={loadError}
          onRetry={() => {
            setLoadError(null);
            setAttempt((n) => n + 1);
          }}
        />
      )}
      {list === null && loadError === null && <Loading label="Loading API tokens…" />}
      {list !== null && (
        <>
          <form
            className="token-form"
            onSubmit={(event) => {
              event.preventDefault();
              void create();
            }}
          >
            <div className="field">
              <label className="field__label" htmlFor={nameId}>
                Name
              </label>
              <input
                id={nameId}
                className="field__input"
                maxLength={80}
                value={name}
                onChange={(event) => {
                  setName(event.target.value);
                }}
              />
            </div>
            <div className="field">
              <label className="field__label" htmlFor={daysId}>
                Expires after
              </label>
              <select
                id={daysId}
                className="field__input"
                value={days}
                onChange={(event) => {
                  setDays(Number(event.target.value));
                }}
              >
                {list.lifetimes_days.map((option) => (
                  <option key={option} value={option}>
                    {option} days
                  </option>
                ))}
              </select>
            </div>
            <button
              type="submit"
              className="button button--primary"
              disabled={busy || full || name.trim().length === 0}
            >
              Create token
            </button>
          </form>
          {full && (
            <p className="panel__text">
              You have {list.max_tokens} tokens, the most you can keep. Delete one to create
              another.
            </p>
          )}
          {error !== null && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}
          {list.items.length === 0 ? (
            <p className="panel__text">{NO_TOKENS}</p>
          ) : (
            <table className="table">
              <caption className="visually-hidden">Your API tokens</caption>
              <thead>
                <tr>
                  <th scope="col">Name</th>
                  <th scope="col">Starts with</th>
                  <th scope="col">Created</th>
                  <th scope="col">Expires</th>
                  <th scope="col">Last used</th>
                  <th scope="col">
                    <span className="visually-hidden">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {list.items.map((token) => (
                  <TokenRow
                    key={token.id}
                    token={token}
                    onDeleted={(id) => {
                      setList((previous) =>
                        previous === null
                          ? previous
                          : { ...previous, items: previous.items.filter((item) => item.id !== id) },
                      );
                    }}
                  />
                ))}
              </tbody>
            </table>
          )}
        </>
      )}
    </main>
  );
}
