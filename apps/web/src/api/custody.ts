/**
 * A case's evidence items and their chain of custody
 * (`/cases/{id}/evidence-items`, `/cases/{id}/custody`). Types mirror
 * apps/api/src/nightloom_api/routers/evidence_items.py.
 *
 * Uploads send the file itself as the request body (at most 25 MB). Refusals
 * carry user-safe messages: `409` (the case keeps this file already; closed
 * case), `413` (too large), `415` (not a kept file type).
 *
 * Evidence bundles (`/cases/{id}/evidence-bundle`, owners) download through a
 * plain link like the graph export, after `…/evidence-bundle/check` has run
 * the same checks (403, 409, 413, 422, 429). Mirrors
 * apps/api/src/nightloom_api/routers/evidence_bundle.py.
 */
import { API_BASE, apiRequest, UnexpectedResponseError, type ApiRequestOptions } from "./client";

type CallOptions = Pick<ApiRequestOptions, "signal" | "fetchImpl" | "timeoutMs">;

export const MAX_UPLOAD_BYTES = 25 * 1024 * 1024;
/** What the file picker offers (the server checks each file's content too). */
export const ACCEPTED_FILES =
  ".pdf,.png,.jpg,.jpeg,.gif,.webp,.txt,.log,.md,.csv,.json,.eml,.html,.htm,.docx,.xlsx,.odt";
export const CUSTODY_ACTIONS = [
  "captured",
  "uploaded",
  "accessed",
  "attached",
  "detached",
  "described",
  "verified",
  "removed",
  "exported",
] as const;
export type CustodyAction = (typeof CUSTODY_ACTIONS)[number];

/** Mirrors `EvidenceOut`. */
export interface EvidenceItem {
  id: string;
  kind: "upload" | "screenshot";
  sha256: string;
  filename: string | null;
  content_type: string;
  size: number | null;
  description: string | null;
  entity_key: string | null;
  added_by: string | null;
  added_by_name: string | null;
  added_at: string;
  removed_at: string | null;
  inline: boolean;
}

/** Mirrors `CustodyEventOut`. */
export interface CustodyEvent {
  id: number;
  evidence_id: string;
  /** The file's name, or "Screenshot of …". */
  evidence_label: string;
  occurred_at: string;
  action: CustodyAction;
  actor_user_id: string | null;
  actor_name: string;
  sha256: string;
  details: Record<string, unknown>;
  hash: string;
}

export interface EvidenceDetail extends EvidenceItem {
  events: CustodyEvent[];
}

export interface ChainCheck {
  ok: boolean;
  events: number;
  first_broken_id: number | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const isString = (value: unknown): value is string => typeof value === "string";
const isNullableString = (value: unknown): value is string | null =>
  value === null || isString(value);
const isHash = (value: unknown): value is string => isString(value) && /^[0-9a-f]{64}$/.test(value);

export function isEvidenceItem(value: unknown): value is EvidenceItem {
  return (
    isRecord(value) &&
    isString(value["id"]) &&
    (value["kind"] === "upload" || value["kind"] === "screenshot") &&
    isHash(value["sha256"]) &&
    isNullableString(value["filename"]) &&
    isString(value["content_type"]) &&
    (value["size"] === null || typeof value["size"] === "number") &&
    isNullableString(value["description"]) &&
    isNullableString(value["entity_key"]) &&
    isNullableString(value["added_by"]) &&
    isNullableString(value["added_by_name"]) &&
    isString(value["added_at"]) &&
    isNullableString(value["removed_at"]) &&
    typeof value["inline"] === "boolean"
  );
}

export function isCustodyEvent(value: unknown): value is CustodyEvent {
  return (
    isRecord(value) &&
    typeof value["id"] === "number" &&
    isString(value["evidence_id"]) &&
    isString(value["evidence_label"]) &&
    isString(value["occurred_at"]) &&
    (CUSTODY_ACTIONS as readonly unknown[]).includes(value["action"]) &&
    isNullableString(value["actor_user_id"]) &&
    isString(value["actor_name"]) &&
    isHash(value["sha256"]) &&
    isRecord(value["details"]) &&
    isHash(value["hash"])
  );
}

function expectDetail(body: unknown, status: number): EvidenceDetail {
  if (
    !isEvidenceItem(body) ||
    !Array.isArray((body as unknown as Record<string, unknown>)["events"]) ||
    !((body as unknown as Record<string, unknown>)["events"] as unknown[]).every(isCustodyEvent)
  ) {
    throw new UnexpectedResponseError(status);
  }
  return body as EvidenceDetail;
}

const items = (caseId: string) => `/cases/${encodeURIComponent(caseId)}/evidence-items`;
const item = (caseId: string, id: string) => `${items(caseId)}/${encodeURIComponent(id)}`;

/** Where the browser opens or downloads an item's file (recorded in its custody). */
export function evidenceFileUrl(caseId: string, id: string): string {
  return `${API_BASE}${item(caseId, id)}/file`;
}

export async function listEvidence(
  caseId: string,
  { entity, includeRemoved = false }: { entity?: string; includeRemoved?: boolean } = {},
  options: CallOptions = {},
): Promise<EvidenceItem[]> {
  const query = new URLSearchParams();
  if (entity !== undefined) query.set("entity", entity);
  if (includeRemoved) query.set("include_removed", "true");
  const suffix = query.size > 0 ? `?${query.toString()}` : "";
  const body = await apiRequest(`${items(caseId)}${suffix}`, options);
  if (!isRecord(body) || !Array.isArray(body["items"]) || !body["items"].every(isEvidenceItem)) {
    throw new UnexpectedResponseError(200);
  }
  return body["items"];
}

export async function getEvidence(
  caseId: string,
  id: string,
  options: CallOptions = {},
): Promise<EvidenceDetail> {
  return expectDetail(await apiRequest(item(caseId, id), options), 200);
}

export async function uploadEvidence(
  caseId: string,
  file: File,
  { entityKey, description }: { entityKey?: string | null; description?: string },
  options: CallOptions = {},
): Promise<EvidenceDetail> {
  const query = new URLSearchParams({ filename: file.name });
  if (entityKey) query.set("entity_key", entityKey);
  if (description) query.set("description", description);
  const body = await apiRequest(`${items(caseId)}?${query.toString()}`, {
    timeoutMs: 120_000,
    ...options,
    method: "POST",
    rawBody: file,
  });
  return expectDetail(body, 201);
}

export async function changeEvidence(
  caseId: string,
  id: string,
  change: { entity_key?: string | null; description?: string | null },
  options: CallOptions = {},
): Promise<EvidenceDetail> {
  const body = await apiRequest(item(caseId, id), { ...options, method: "PATCH", body: change });
  return expectDetail(body, 200);
}

export async function verifyEvidence(
  caseId: string,
  id: string,
  options: CallOptions = {},
): Promise<boolean> {
  const body = await apiRequest(`${item(caseId, id)}/verify`, { ...options, method: "POST" });
  if (!isRecord(body) || typeof body["matches"] !== "boolean") {
    throw new UnexpectedResponseError(200);
  }
  return body["matches"];
}

export async function removeEvidence(
  caseId: string,
  id: string,
  reason: string,
  options: CallOptions = {},
): Promise<EvidenceDetail> {
  const body = await apiRequest(`${item(caseId, id)}/remove`, {
    ...options,
    method: "POST",
    body: { reason },
  });
  return expectDetail(body, 200);
}

/** The case's custody log, newest first; `before` pages to older events. */
export async function listCustody(
  caseId: string,
  before: number | null = null,
  options: CallOptions = {},
): Promise<CustodyEvent[]> {
  const suffix = before === null ? "" : `?before=${String(before)}`;
  const body = await apiRequest(`/cases/${encodeURIComponent(caseId)}/custody${suffix}`, options);
  if (!isRecord(body) || !Array.isArray(body["items"]) || !body["items"].every(isCustodyEvent)) {
    throw new UnexpectedResponseError(200);
  }
  return body["items"];
}

export async function verifyCustody(
  caseId: string,
  options: CallOptions = {},
): Promise<ChainCheck> {
  const body = await apiRequest(`/cases/${encodeURIComponent(caseId)}/custody/verify`, options);
  if (
    !isRecord(body) ||
    typeof body["ok"] !== "boolean" ||
    typeof body["events"] !== "number" ||
    !(body["first_broken_id"] === null || typeof body["first_broken_id"] === "number")
  ) {
    throw new UnexpectedResponseError(200);
  }
  return {
    ok: body["ok"],
    events: body["events"],
    first_broken_id: body["first_broken_id"],
  };
}

// --- evidence bundles ------------------------------------------------------------------

/** How many files a bundle request may name (included or left out). */
export const MAX_BUNDLE_CHOSEN = 100;

/** All the case's files (`{}`), the ones named, or all but the ones named. */
export interface BundleSelection {
  item?: string[];
  exclude?: string[];
}

/** Mirrors `BundleCheckOut`. */
export interface BundleCheck {
  items: number;
  bytes: number;
  max_items: number;
  max_bytes: number;
  exports_remaining: number;
}

/**
 * The shortest way to name the ticked files: none (all of them), the ticked
 * ones or the unticked ones. `null` when both lists are too long for a link.
 */
export function bundleSelection(
  all: readonly string[],
  ticked: ReadonlySet<string>,
): BundleSelection | null {
  const chosen = all.filter((id) => ticked.has(id));
  if (chosen.length === all.length) return {};
  const left = all.filter((id) => !ticked.has(id));
  if (chosen.length <= left.length && chosen.length <= MAX_BUNDLE_CHOSEN) return { item: chosen };
  if (left.length <= MAX_BUNDLE_CHOSEN) return { exclude: left };
  return chosen.length <= MAX_BUNDLE_CHOSEN ? { item: chosen } : null;
}

function bundleQuery(selection: BundleSelection): string {
  const params = new URLSearchParams();
  for (const id of selection.item ?? []) params.append("item", id);
  for (const id of selection.exclude ?? []) params.append("exclude", id);
  const query = params.toString();
  return query === "" ? "" : `?${query}`;
}

const bundlePath = (caseId: string) => `/cases/${encodeURIComponent(caseId)}/evidence-bundle`;

/** The download link (relative, same origin). */
export function bundleUrl(caseId: string, selection: BundleSelection): string {
  return `${API_BASE}${bundlePath(caseId)}${bundleQuery(selection)}`;
}

/** GET …/evidence-bundle/check: would this bundle be allowed? Throws the API's refusal. */
export async function checkBundle(
  caseId: string,
  selection: BundleSelection,
  options: CallOptions = {},
): Promise<BundleCheck> {
  const body = await apiRequest(`${bundlePath(caseId)}/check${bundleQuery(selection)}`, options);
  if (
    !isRecord(body) ||
    !["items", "bytes", "max_items", "max_bytes", "exports_remaining"].every(
      (key) => typeof body[key] === "number",
    )
  ) {
    throw new UnexpectedResponseError(200);
  }
  return body as unknown as BundleCheck;
}
