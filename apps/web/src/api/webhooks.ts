/**
 * Typed calls for a case's webhooks (`/cases/{id}/webhooks`, owners only).
 * Types mirror apps/api/src/nightloom_api/webhooks/schemas.py.
 *
 * Adding one answers `422` (a URL Nightloom will not send to, with a plain
 * message) and `409` (case not open, or 5 webhooks already).
 */
import { apiRequest, UnexpectedResponseError, type ApiRequestOptions } from "./client";

type CallOptions = Pick<ApiRequestOptions, "signal" | "timeoutMs" | "fetchImpl">;

export const WEBHOOK_EVENTS = [
  "ct_alert.created",
  "scan_run.ended",
  "scheduled_run.changed",
] as const;
export type WebhookEvent = (typeof WEBHOOK_EVENTS)[number];
export const WEBHOOK_FORMATS = ["json", "slack", "discord"] as const;
export type WebhookFormat = (typeof WEBHOOK_FORMATS)[number];
export const DELIVERY_STATUSES = ["pending", "delivered", "failed"] as const;
export type DeliveryStatus = (typeof DELIVERY_STATUSES)[number];

/** Mirrors `DeliveryOut`. */
export interface Delivery {
  id: string;
  /** One of {@link WEBHOOK_EVENTS}, or "webhook.test". */
  event: string;
  status: DeliveryStatus;
  attempts: number;
  /** The last attempt's HTTP status, and why it failed ("timeout", "not_public", ...). */
  response_status: number | null;
  error: string | null;
  created_at: string;
  delivered_at: string | null;
}

/** Mirrors `WebhookOut`. */
export interface Webhook {
  id: string;
  /** Scheme and host only: the path of a Slack or Discord URL is a secret. */
  url: string;
  host: string;
  format: WebhookFormat;
  events: string[];
  enabled: boolean;
  /** "failing" when Nightloom paused it after deliveries kept failing. */
  disabled_reason: string | null;
  consecutive_failures: number;
  created_by: string | null;
  created_at: string;
  last_delivery: Delivery | null;
}

/** A new webhook, or one whose secret was replaced: the only time the secret is shown. */
export interface WebhookWithSecret extends Webhook {
  secret: string;
}

export interface WebhookList {
  items: Webhook[];
  max_webhooks: number;
  /** Whether the operator allows plain HTTP and private addresses. */
  allow_private: boolean;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const isString = (value: unknown): value is string => typeof value === "string";
const orNull = (value: unknown) => value === null || isString(value);
const isCount = (value: unknown): value is number =>
  typeof value === "number" && Number.isInteger(value) && value >= 0;

export function isDelivery(value: unknown): value is Delivery {
  return (
    isRecord(value) &&
    isString(value["id"]) &&
    isString(value["event"]) &&
    (DELIVERY_STATUSES as readonly unknown[]).includes(value["status"]) &&
    isCount(value["attempts"]) &&
    (value["response_status"] === null || isCount(value["response_status"])) &&
    orNull(value["error"]) &&
    isString(value["created_at"]) &&
    orNull(value["delivered_at"])
  );
}

export function isWebhook(value: unknown): value is Webhook {
  return (
    isRecord(value) &&
    isString(value["id"]) &&
    isString(value["url"]) &&
    isString(value["host"]) &&
    (WEBHOOK_FORMATS as readonly unknown[]).includes(value["format"]) &&
    Array.isArray(value["events"]) &&
    value["events"].every(isString) &&
    typeof value["enabled"] === "boolean" &&
    orNull(value["disabled_reason"]) &&
    isCount(value["consecutive_failures"]) &&
    orNull(value["created_by"]) &&
    isString(value["created_at"]) &&
    (value["last_delivery"] === null || isDelivery(value["last_delivery"]))
  );
}

function withSecret(value: unknown): WebhookWithSecret {
  if (!isWebhook(value) || !isString((value as unknown as Record<string, unknown>)["secret"])) {
    throw new UnexpectedResponseError(200);
  }
  return value as WebhookWithSecret;
}

const path = (caseId: string) => `/cases/${encodeURIComponent(caseId)}/webhooks`;
const one = (caseId: string, id: string) => `${path(caseId)}/${encodeURIComponent(id)}`;

/** GET /cases/{id}/webhooks. */
export async function listWebhooks(
  caseId: string,
  options: CallOptions = {},
): Promise<WebhookList> {
  const body = await apiRequest(path(caseId), options);
  if (
    !isRecord(body) ||
    !Array.isArray(body["items"]) ||
    !body["items"].every(isWebhook) ||
    !isCount(body["max_webhooks"]) ||
    typeof body["allow_private"] !== "boolean"
  ) {
    throw new UnexpectedResponseError(200);
  }
  return body as unknown as WebhookList;
}

export interface WebhookInput {
  url: string;
  events: WebhookEvent[];
  format: WebhookFormat;
}

/** POST /cases/{id}/webhooks: the answer holds the secret, once. */
export async function addWebhook(
  caseId: string,
  input: WebhookInput,
  options: CallOptions = {},
): Promise<WebhookWithSecret> {
  return withSecret(await apiRequest(path(caseId), { ...options, method: "POST", body: input }));
}

/** PATCH /cases/{id}/webhooks/{webhook_id}: pause, resume, change events or format. */
export async function updateWebhook(
  caseId: string,
  id: string,
  changes: { enabled?: boolean; events?: WebhookEvent[]; format?: WebhookFormat },
  options: CallOptions = {},
): Promise<Webhook> {
  const body = await apiRequest(one(caseId, id), { ...options, method: "PATCH", body: changes });
  if (!isWebhook(body)) throw new UnexpectedResponseError(200);
  return body;
}

/** POST …/secret: a new signing secret, shown once. */
export async function replaceSecret(
  caseId: string,
  id: string,
  options: CallOptions = {},
): Promise<WebhookWithSecret> {
  return withSecret(await apiRequest(`${one(caseId, id)}/secret`, { ...options, method: "POST" }));
}

/** POST …/test: a test event, sent within a minute. */
export async function sendTest(
  caseId: string,
  id: string,
  options: CallOptions = {},
): Promise<Delivery> {
  const body = await apiRequest(`${one(caseId, id)}/test`, { ...options, method: "POST" });
  if (!isDelivery(body)) throw new UnexpectedResponseError(202);
  return body;
}

/** GET …/deliveries: the 20 newest. */
export async function listDeliveries(
  caseId: string,
  id: string,
  options: CallOptions = {},
): Promise<Delivery[]> {
  const body = await apiRequest(`${one(caseId, id)}/deliveries`, options);
  if (!isRecord(body) || !Array.isArray(body["items"]) || !body["items"].every(isDelivery)) {
    throw new UnexpectedResponseError(200);
  }
  return body["items"];
}

/** DELETE /cases/{id}/webhooks/{webhook_id} (also in a closed case). */
export async function deleteWebhook(
  caseId: string,
  id: string,
  options: CallOptions = {},
): Promise<void> {
  await apiRequest(one(caseId, id), { ...options, method: "DELETE" });
}
