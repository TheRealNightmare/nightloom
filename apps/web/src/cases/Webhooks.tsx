import { useEffect, useId, useState, type SubmitEvent } from "react";

import type { Case } from "../api/cases";
import { RequestAbortedError } from "../api/client";
import {
  addWebhook,
  deleteWebhook,
  listDeliveries,
  listWebhooks,
  replaceSecret,
  sendTest,
  updateWebhook,
  WEBHOOK_EVENTS,
  WEBHOOK_FORMATS,
  type Delivery,
  type Webhook,
  type WebhookEvent,
  type WebhookFormat,
  type WebhookList,
} from "../api/webhooks";
import { Modal } from "../components/Modal";
import { LoadError } from "./Feedback";
import { RelativeTime } from "./RelativeTime";
import { CopyButton } from "./VerifiedDomains";
import { describeCaseError } from "./errors";
import {
  deliveryText,
  EVENT_LABELS,
  eventLabel,
  FORMAT_LABELS,
  PRIVATE_HINT,
  SECRET_HINT,
  WEBHOOKS_HINT,
  webhookState,
} from "./webhookText";

function Deliveries({ caseId, webhook }: { caseId: string; webhook: Webhook }) {
  const [items, setItems] = useState<Delivery[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    listDeliveries(caseId, webhook.id, { signal: controller.signal }).then(
      setItems,
      (caught: unknown) => {
        if (!(caught instanceof RequestAbortedError)) setError(describeCaseError(caught));
      },
    );
    return () => {
      controller.abort();
    };
  }, [caseId, webhook.id]);
  if (error !== null) return <p className="form-error">{error}</p>;
  if (items === null) return <p className="table__muted">Loading deliveries…</p>;
  if (items.length === 0) return <p className="table__muted">Nothing sent yet.</p>;
  return (
    <ul className="webhook__deliveries" aria-label={`Deliveries to ${webhook.host}`}>
      {items.map((item) => (
        <li key={item.id}>
          <span>{eventLabel(item.event)}</span>{" "}
          <span className="table__muted">
            · {deliveryText(item)} · <RelativeTime iso={item.created_at} />
          </span>
        </li>
      ))}
    </ul>
  );
}

/** Owners: where Nightloom sends this case's events. */
export function Webhooks({ value }: { value: Case }) {
  const id = useId();
  const open = value.status === "open";
  const [list, setList] = useState<WebhookList | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const [url, setUrl] = useState("");
  const [format, setFormat] = useState<WebhookFormat>("json");
  const [events, setEvents] = useState<WebhookEvent[]>([
    "ct_alert.created",
    "scheduled_run.changed",
  ]);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [secret, setSecret] = useState<{ host: string; secret: string } | null>(null);
  const [shown, setShown] = useState<string | null>(null);
  const [deleting, setDeleting] = useState<Webhook | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    listWebhooks(value.id, { signal: controller.signal }).then(
      (loaded) => {
        setList(loaded);
        setLoadError(null);
      },
      (caught: unknown) => {
        if (!(caught instanceof RequestAbortedError)) setLoadError(describeCaseError(caught));
      },
    );
    return () => {
      controller.abort();
    };
  }, [value.id, attempt]);

  const replace = (next: Webhook) => {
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
      setError(describeCaseError(caught));
    }
  };

  const add = async (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (pending) return;
    if (url.trim() === "") {
      setError("Give the URL to send to.");
      return;
    }
    if (events.length === 0) {
      setError("Choose at least one event.");
      return;
    }
    setPending(true);
    await act(async () => {
      const created = await addWebhook(value.id, { url, events, format });
      const { secret: shownSecret, ...webhook } = created;
      setList((current) =>
        current === null ? current : { ...current, items: [...current.items, webhook] },
      );
      setSecret({ host: created.host, secret: shownSecret });
      setUrl("");
    });
    setPending(false);
  };

  const full = list !== null && list.items.length >= list.max_webhooks;

  return (
    <section aria-labelledby={`${id}-title`} className="section">
      <h2 id={`${id}-title`} className="section__title">
        Webhooks
      </h2>
      <p className="section__hint">{WEBHOOKS_HINT}</p>
      {open && list !== null && !full && (
        <form
          noValidate
          className="webhook__add"
          aria-label="Add a webhook"
          onSubmit={(event) => {
            void add(event);
          }}
        >
          <div className="field">
            <label className="field__label" htmlFor={`${id}-url`}>
              URL
            </label>
            <input
              id={`${id}-url`}
              className="field__input"
              type="url"
              value={url}
              placeholder="https://hooks.example.org/nightloom"
              autoComplete="off"
              spellCheck={false}
              aria-describedby={list.allow_private ? `${id}-private` : undefined}
              onChange={(event) => {
                setUrl(event.target.value);
              }}
            />
            {list.allow_private && (
              <p className="field__hint" id={`${id}-private`}>
                {PRIVATE_HINT}
              </p>
            )}
          </div>
          <div className="field">
            <label className="field__label" htmlFor={`${id}-format`}>
              Send as
            </label>
            <select
              id={`${id}-format`}
              className="field__input"
              value={format}
              onChange={(event) => {
                setFormat(
                  WEBHOOK_FORMATS.find((option) => option === event.target.value) ?? "json",
                );
              }}
            >
              {WEBHOOK_FORMATS.map((option) => (
                <option key={option} value={option}>
                  {FORMAT_LABELS[option]}
                </option>
              ))}
            </select>
          </div>
          <fieldset className="field">
            <legend className="field__label">Send when</legend>
            {WEBHOOK_EVENTS.map((option) => (
              <label key={option} className="checkbox">
                <input
                  type="checkbox"
                  checked={events.includes(option)}
                  onChange={(event) => {
                    const on = event.target.checked;
                    setEvents((current) =>
                      on ? [...current, option] : current.filter((item) => item !== option),
                    );
                  }}
                />
                <span>{EVENT_LABELS[option]}</span>
              </label>
            ))}
          </fieldset>
          <div className="button-row">
            <button type="submit" className="button" disabled={pending}>
              {pending ? "Adding…" : "Add webhook"}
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
      {list !== null && list.items.length === 0 && (
        <p className="table__muted">No webhooks. Nothing leaves Nightloom for this case.</p>
      )}
      {list !== null && list.items.length > 0 && (
        <ul className="verification__list" aria-label="Webhooks">
          {list.items.map((item) => {
            const deliveriesOpen = shown === item.id;
            return (
              <li key={item.id} className="verification" aria-label={item.host}>
                <div className="verification__head">
                  <strong className="verification__domain">
                    <code>{item.url}</code>
                  </strong>
                  <span
                    className="job-status"
                    data-status={item.enabled ? "succeeded" : "cancelled"}
                  >
                    {webhookState(item)}
                  </span>
                </div>
                <p className="job__meta">
                  {FORMAT_LABELS[item.format]} ·{" "}
                  {item.events.map((event) => eventLabel(event)).join(", ")}
                  {item.last_delivery !== null && (
                    <>
                      {" "}
                      · last: {deliveryText(item.last_delivery)},{" "}
                      <RelativeTime iso={item.last_delivery.created_at} />
                    </>
                  )}
                </p>
                <div className="button-row">
                  <button
                    type="button"
                    className="button button--small"
                    aria-label={`Send a test to ${item.host}`}
                    onClick={() => {
                      void act(async () => {
                        await sendTest(value.id, item.id);
                        setNotice(
                          `A test to ${item.host} is on its way; it arrives within a minute.`,
                        );
                      });
                    }}
                  >
                    Send test
                  </button>
                  <button
                    type="button"
                    className="button button--ghost button--small"
                    aria-label={`${item.enabled ? "Pause" : "Resume"} ${item.host}`}
                    onClick={() => {
                      void act(async () => {
                        replace(await updateWebhook(value.id, item.id, { enabled: !item.enabled }));
                      });
                    }}
                  >
                    {item.enabled ? "Pause" : "Resume"}
                  </button>
                  <button
                    type="button"
                    className="button button--ghost button--small"
                    aria-expanded={deliveriesOpen}
                    onClick={() => {
                      setShown(deliveriesOpen ? null : item.id);
                    }}
                  >
                    {deliveriesOpen ? "Hide deliveries" : "Deliveries"}
                  </button>
                  <button
                    type="button"
                    className="button button--ghost button--small"
                    aria-label={`New secret for ${item.host}`}
                    onClick={() => {
                      void act(async () => {
                        const changed = await replaceSecret(value.id, item.id);
                        const { secret: newSecret, ...webhook } = changed;
                        replace(webhook);
                        setSecret({ host: changed.host, secret: newSecret });
                      });
                    }}
                  >
                    New secret
                  </button>
                  <button
                    type="button"
                    className="button button--ghost button--small"
                    aria-label={`Delete ${item.host}`}
                    onClick={() => {
                      setDeleting(item);
                    }}
                  >
                    Delete
                  </button>
                </div>
                {deliveriesOpen && <Deliveries caseId={value.id} webhook={item} />}
              </li>
            );
          })}
        </ul>
      )}
      {secret !== null && (
        <Modal
          title={`Signing secret for ${secret.host}`}
          description={SECRET_HINT}
          onClose={() => {
            setSecret(null);
          }}
        >
          <p className="webhook__secret">
            <code>{secret.secret}</code>{" "}
            <CopyButton text={secret.secret} label="the signing secret" />
          </p>
          <div className="dialog__actions">
            <button
              type="button"
              className="button button--primary"
              onClick={() => {
                setSecret(null);
              }}
            >
              Done
            </button>
          </div>
        </Modal>
      )}
      {deleting !== null && (
        <Modal
          title={`Delete the webhook to ${deleting.host}?`}
          description="Nightloom stops sending to it. Its deliveries are deleted too."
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
                const target = deleting;
                setDeleting(null);
                void act(async () => {
                  await deleteWebhook(value.id, target.id);
                  setList((current) =>
                    current === null
                      ? current
                      : { ...current, items: current.items.filter((i) => i.id !== target.id) },
                  );
                });
              }}
            >
              Delete
            </button>
          </div>
        </Modal>
      )}
    </section>
  );
}
