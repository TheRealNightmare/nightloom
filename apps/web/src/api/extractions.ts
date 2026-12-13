/**
 * Finding entities in pasted text (`/cases/{id}/extractions`): fixed rules at
 * once, names with the member's AI provider in the worker (poll the
 * extraction). Nothing is added here; add the chosen ones with createEntity.
 * Types mirror apps/api/src/nightloom_api/ai/schemas.py.
 */
import { isEntityType, type EntityType } from "../domain/entities";
import { apiRequest, UnexpectedResponseError, type ApiRequestOptions } from "./client";

type CallOptions = Pick<ApiRequestOptions, "signal" | "fetchImpl" | "timeoutMs">;

/** The API's limit on pasted text, and how much of it the model reads. */
export const MAX_TEXT_CHARS = 50_000;
export const MAX_AI_CHARS = 20_000;

/** Mirrors `FindingOut`. */
export interface Finding {
  type: EntityType;
  /** Normalized, as the graph would hold it. */
  value: string;
  key: string;
  /** As written in the text. */
  written: string;
  /** The sentence it was found in. */
  context: string;
  source: "rules" | "ai";
  english: string | null;
}

/** Mirrors `ExtractionOut`. */
export interface Extraction {
  id: string;
  status: "queued" | "running" | "done" | "failed";
  use_ai: boolean;
  findings: Finding[];
  person_skipped: number;
  truncated: boolean;
  error: string | null;
  preset_title: string | null;
  model: string | null;
  local: boolean;
  created_at: string;
  finished_at: string | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const isString = (value: unknown): value is string => typeof value === "string";
const isNullableString = (value: unknown): value is string | null =>
  value === null || isString(value);

function isFinding(value: unknown): value is Finding {
  return (
    isRecord(value) &&
    isString(value["type"]) &&
    isEntityType(value["type"]) &&
    isString(value["value"]) &&
    isString(value["key"]) &&
    isString(value["written"]) &&
    isString(value["context"]) &&
    (value["source"] === "rules" || value["source"] === "ai") &&
    isNullableString(value["english"] ?? null)
  );
}

export function isExtraction(value: unknown): value is Extraction {
  return (
    isRecord(value) &&
    isString(value["id"]) &&
    ["queued", "running", "done", "failed"].includes(value["status"] as string) &&
    typeof value["use_ai"] === "boolean" &&
    Array.isArray(value["findings"]) &&
    value["findings"].every(isFinding) &&
    typeof value["person_skipped"] === "number" &&
    typeof value["truncated"] === "boolean" &&
    isNullableString(value["error"]) &&
    isNullableString(value["preset_title"]) &&
    isNullableString(value["model"]) &&
    typeof value["local"] === "boolean" &&
    isString(value["created_at"]) &&
    isNullableString(value["finished_at"])
  );
}

function expectExtraction(body: unknown, status: number): Extraction {
  if (!isExtraction(body)) throw new UnexpectedResponseError(status);
  return { ...body, findings: body.findings.map((f) => ({ ...f, english: f.english ?? null })) };
}

const base = (caseId: string) => `/cases/${encodeURIComponent(caseId)}/extractions`;

/** POST …/extractions: the rules' findings at once; with `useAi`, names follow (poll). */
export async function createExtraction(
  caseId: string,
  text: string,
  useAi: boolean,
  providerId: string | null,
  options: CallOptions = {},
): Promise<Extraction> {
  const body: Record<string, unknown> = { text, use_ai: useAi };
  if (useAi && providerId !== null) body["provider_id"] = providerId;
  return expectExtraction(
    await apiRequest(base(caseId), { ...options, method: "POST", body }),
    201,
  );
}

export async function getExtraction(
  caseId: string,
  id: string,
  options: CallOptions = {},
): Promise<Extraction> {
  return expectExtraction(
    await apiRequest(`${base(caseId)}/${encodeURIComponent(id)}`, options),
    200,
  );
}
