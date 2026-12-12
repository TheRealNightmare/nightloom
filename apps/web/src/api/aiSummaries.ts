/**
 * AI case summaries (`/cases/{id}/ai-summaries`) and the user's own AI usage
 * (`/me/ai-usage`). Types mirror apps/api/src/nightloom_api/ai/schemas.py.
 *
 * Asking answers `202` with a queued summary; poll the list for the outcome.
 * It answers `409` (no provider, no model, a cloud provider in a case limited
 * to local models, a summary already being written), `422` (not one of your
 * providers) and `503` (AI not set up), each with a user-safe `detail`.
 */
import { apiRequest, UnexpectedResponseError, type ApiRequestOptions } from "./client";

type CallOptions = Pick<ApiRequestOptions, "signal" | "fetchImpl" | "timeoutMs">;

export const SUMMARY_STATUSES = ["queued", "running", "done", "failed"] as const;
export type SummaryStatus = (typeof SUMMARY_STATUSES)[number];

/** Mirrors `SummaryOut`. */
export interface AiSummary {
  id: string;
  status: SummaryStatus;
  /** Headings ("## ") and bullets ("- "); plain text otherwise. */
  text: string | null;
  error: string | null;
  requested_by: string | null;
  requested_by_name: string | null;
  preset: string;
  preset_title: string;
  model: string;
  local: boolean;
  entities_sent: number;
  relationships_sent: number;
  person_skipped: number;
  truncated: boolean;
  input_tokens: number | null;
  output_tokens: number | null;
  created_at: string;
  finished_at: string | null;
}

/** Mirrors `UsageRow`. */
export interface AiUsageRow {
  feature: string;
  preset: string;
  preset_title: string;
  model: string;
  requests: number;
  input_tokens: number;
  output_tokens: number;
}

export interface AiUsage {
  since: string;
  items: AiUsageRow[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const isString = (value: unknown): value is string => typeof value === "string";
const isNullableString = (value: unknown): value is string | null =>
  value === null || isString(value);
const isCount = (value: unknown): value is number =>
  typeof value === "number" && Number.isInteger(value) && value >= 0;
const isNullableCount = (value: unknown): value is number | null =>
  value === null || isCount(value);

export function isAiSummary(value: unknown): value is AiSummary {
  return (
    isRecord(value) &&
    isString(value["id"]) &&
    (SUMMARY_STATUSES as readonly unknown[]).includes(value["status"]) &&
    isNullableString(value["text"]) &&
    isNullableString(value["error"]) &&
    isNullableString(value["requested_by"]) &&
    isNullableString(value["requested_by_name"]) &&
    isString(value["preset"]) &&
    isString(value["preset_title"]) &&
    isString(value["model"]) &&
    typeof value["local"] === "boolean" &&
    isCount(value["entities_sent"]) &&
    isCount(value["relationships_sent"]) &&
    isCount(value["person_skipped"]) &&
    typeof value["truncated"] === "boolean" &&
    isNullableCount(value["input_tokens"]) &&
    isNullableCount(value["output_tokens"]) &&
    isString(value["created_at"]) &&
    isNullableString(value["finished_at"])
  );
}

function isUsageRow(value: unknown): value is AiUsageRow {
  return (
    isRecord(value) &&
    isString(value["feature"]) &&
    isString(value["preset"]) &&
    isString(value["preset_title"]) &&
    isString(value["model"]) &&
    isCount(value["requests"]) &&
    isCount(value["input_tokens"]) &&
    isCount(value["output_tokens"])
  );
}

const summariesPath = (caseId: string) => `/cases/${encodeURIComponent(caseId)}/ai-summaries`;

/** GET /cases/{id}/ai-summaries: newest first (at most 5). */
export async function listAiSummaries(
  caseId: string,
  options: CallOptions = {},
): Promise<AiSummary[]> {
  const body = await apiRequest(summariesPath(caseId), options);
  if (!isRecord(body) || !Array.isArray(body["items"]) || !body["items"].every(isAiSummary)) {
    throw new UnexpectedResponseError(200);
  }
  return body["items"];
}

/** POST /cases/{id}/ai-summaries: with `providerId`, or your default provider. */
export async function requestAiSummary(
  caseId: string,
  providerId: string | null = null,
  options: CallOptions = {},
): Promise<AiSummary> {
  const body = await apiRequest(summariesPath(caseId), {
    ...options,
    method: "POST",
    body: providerId === null ? {} : { provider_id: providerId },
  });
  if (!isAiSummary(body)) throw new UnexpectedResponseError(202);
  return body;
}

/** GET /me/ai-usage: this month's requests (UTC), by feature and model. */
export async function getAiUsage(options: CallOptions = {}): Promise<AiUsage> {
  const body = await apiRequest("/me/ai-usage", options);
  if (
    !isRecord(body) ||
    !isString(body["since"]) ||
    !Array.isArray(body["items"]) ||
    !body["items"].every(isUsageRow)
  ) {
    throw new UnexpectedResponseError(200);
  }
  return { since: body["since"], items: body["items"] };
}
