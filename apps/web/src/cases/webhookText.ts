/** Fixed texts for a case's webhooks (Settings → Webhooks). */
import type { Delivery, Webhook, WebhookEvent, WebhookFormat } from "../api/webhooks";

export const WEBHOOKS_HINT =
  "Nightloom tells another service when something happens in this case: a signed POST with counts and a link, never the entities themselves.";

export const EVENT_LABELS: Record<WebhookEvent, string> = {
  "ct_alert.created": "New certificate alert",
  "scan_run.ended": "A profile or pattern run ended",
  "scheduled_run.changed": "A scheduled run found something new",
};

export const FORMAT_LABELS: Record<WebhookFormat, string> = {
  json: "Nightloom JSON (signed)",
  slack: "Slack incoming webhook",
  discord: "Discord webhook",
};

export const SECRET_HINT =
  "Copy it now: Nightloom shows it only once. Check each request's X-Nightloom-Signature, v1= followed by the HMAC-SHA256 of the X-Nightloom-Timestamp, a dot and the body, with this secret.";

export const PRIVATE_HINT =
  "This Nightloom also allows plain HTTP and addresses on its own network.";

const ERRORS: Record<string, string> = {
  timeout: "no answer within 10 seconds",
  connect: "could not connect",
  tls: "the certificate was not accepted",
  not_public: "the address is not public",
  not_allowed: "the address is not allowed",
  network: "a network error",
  paused: "the webhook was paused",
};

/** "Delivered · HTTP 200", "Failed · HTTP 500", "Trying again · no answer within 10 seconds". */
export function deliveryText(delivery: Delivery): string {
  const why =
    delivery.response_status !== null
      ? `HTTP ${String(delivery.response_status)}`
      : delivery.error !== null
        ? (ERRORS[delivery.error] ?? delivery.error)
        : null;
  const state =
    delivery.status === "delivered"
      ? "Delivered"
      : delivery.status === "failed"
        ? "Failed"
        : delivery.attempts === 0
          ? "Waiting to be sent"
          : "Trying again";
  return why === null ? state : `${state} · ${why}`;
}

/** What the webhook's state is, in words. */
export function webhookState(webhook: Webhook): string {
  if (webhook.enabled) return "On";
  return webhook.disabled_reason === "failing"
    ? "Paused by Nightloom: 10 deliveries in a row failed"
    : "Paused";
}

const LABELS: Readonly<Record<string, string | undefined>> = EVENT_LABELS;

export const eventLabel = (event: string): string =>
  event === "webhook.test" ? "Test" : (LABELS[event] ?? event);
