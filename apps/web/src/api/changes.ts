/**
 * Typed call for a case's change log. Types mirror `ChangeOut`, `ChangeCounts`
 * and `ChangeList` in apps/api/src/nightloom_api/changes/schemas.py; the route
 * is in apps/api/src/nightloom_api/routers/changes.py.
 */
import { apiRequest, UnexpectedResponseError, type ApiRequestOptions } from "./client";

type CallOptions = Pick<ApiRequestOptions, "signal" | "timeoutMs" | "fetchImpl">;

export const CHANGE_KINDS = ["entity_added", "relationship_added", "property_changed"] as const;
export type ChangeKind = (typeof CHANGE_KINDS)[number];

/** Mirrors `ChangeOut`. */
export interface Change {
  id: number;
  kind: ChangeKind;
  observed_at: string;
  recorded_at: string;
  /** The entity added or changed, or the relationship's source. */
  entity_key: string;
  entity_type: string;
  sensitivity: string;
  relationship_type: string | null;
  target_key: string | null;
  target_type: string | null;
  property: string | null;
  /** JSON values; `old_value` is null when the property had none. */
  old_value: unknown;
  new_value: unknown;
  /** `shuttle:<name>@<version>` or `manual`. */
  source: string;
  job_id: string | null;
  actor_id: string | null;
}

export type ChangeCounts = Readonly<Record<ChangeKind, number>>;

/** Mirrors `ChangeList`. */
export interface ChangePage {
  items: Change[];
  /** For the next (older) page; null on the last one. */
  next_cursor: string | null;
  /** Per kind, for the whole window (not just this page). */
  counts: ChangeCounts;
}

export interface ChangeQuery {
  /** ISO 8601 instants; observed in `[since, until)`. */
  since?: string | null;
  until?: string | null;
  kinds?: readonly ChangeKind[];
  /** An entity key: its changes and its relationships'. */
  entity?: string | null;
  limit?: number;
  cursor?: string | null;
}

/** Most changes one page holds (the API's limit). */
export const MAX_CHANGE_PAGE = 200;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const isString = (value: unknown): value is string => typeof value === "string";
const isNullableString = (value: unknown): value is string | null =>
  value === null || isString(value);

export function isChangeKind(value: unknown): value is ChangeKind {
  return isString(value) && (CHANGE_KINDS as readonly string[]).includes(value);
}

export function isChange(value: unknown): value is Change {
  return (
    isRecord(value) &&
    typeof value["id"] === "number" &&
    isChangeKind(value["kind"]) &&
    ["observed_at", "recorded_at", "entity_key", "entity_type", "sensitivity", "source"].every(
      (key) => isString(value[key]),
    ) &&
    ["relationship_type", "target_key", "target_type", "property", "job_id", "actor_id"].every(
      (key) => isNullableString(value[key]),
    ) &&
    "old_value" in value &&
    "new_value" in value
  );
}

function isCounts(value: unknown): value is ChangeCounts {
  return isRecord(value) && CHANGE_KINDS.every((kind) => typeof value[kind] === "number");
}

export function isChangePage(value: unknown): value is ChangePage {
  return (
    isRecord(value) &&
    Array.isArray(value["items"]) &&
    value["items"].every(isChange) &&
    isNullableString(value["next_cursor"]) &&
    isCounts(value["counts"])
  );
}

/** GET /cases/{id}/changes (members): newest first. */
export async function listChanges(
  caseId: string,
  { since, until, kinds, entity, limit, cursor }: ChangeQuery = {},
  options: CallOptions = {},
): Promise<ChangePage> {
  const search = new URLSearchParams();
  if (since) search.set("since", since);
  if (until) search.set("until", until);
  for (const kind of kinds ?? []) search.append("kind", kind);
  if (entity) search.set("entity", entity);
  if (limit !== undefined) search.set("limit", String(limit));
  if (cursor) search.set("cursor", cursor);
  const text = search.toString();
  const path = `/cases/${encodeURIComponent(caseId)}/changes${text === "" ? "" : `?${text}`}`;
  const body = await apiRequest(path, options);
  if (!isChangePage(body)) throw new UnexpectedResponseError(200);
  return body;
}
