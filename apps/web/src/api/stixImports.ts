/**
 * Importing a STIX bundle (`/cases/{id}/stix-imports`): upload the file and
 * get back what it holds, then add the entities the member ticked (and the
 * relationships between them). Imports are private to the member. Types
 * mirror apps/api/src/nightloom_api/imports/schemas.py.
 */
import { isEntityType, type EntityType } from "../domain/entities";
import { apiRequest, UnexpectedResponseError, type ApiRequestOptions } from "./client";

type CallOptions = Pick<ApiRequestOptions, "signal" | "fetchImpl" | "timeoutMs">;

/** The API's limits: the bundle's size, and how many entities one import offers. */
export const MAX_BUNDLE_BYTES = 10 * 1024 * 1024;
export const MAX_IMPORT_ENTITIES = 1000;

/** Mirrors `ImportEntityOut`. */
export interface ImportEntity {
  key: string;
  type: EntityType;
  value: string;
  person: boolean;
  /** The bundle's Admiralty rating; F6 when it gave none. */
  admiralty: string;
  confidence: number;
  note: string | null;
}

export interface ImportRelationship {
  type: string;
  source_key: string;
  target_key: string;
}

/** Mirrors `ImportSummary`: what the bundle held that is not offered. */
export interface ImportSummary {
  skipped: Record<string, number>;
  unreadable: number;
  person_skipped: number;
  redacted: number;
  truncated: boolean;
}

/** Mirrors `StixImportOut`. */
export interface StixImport {
  id: string;
  name: string;
  sha256: string;
  created_at: string;
  applied_at: string | null;
  entities: ImportEntity[];
  relationships: ImportRelationship[];
  summary: ImportSummary;
  entities_added: number | null;
  relationships_added: number | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const isString = (value: unknown): value is string => typeof value === "string";
const isNumber = (value: unknown): value is number => typeof value === "number";
const isNullableNumber = (value: unknown): value is number | null =>
  value === null || isNumber(value);

function isImportEntity(value: unknown): value is ImportEntity {
  return (
    isRecord(value) &&
    isString(value["key"]) &&
    isString(value["type"]) &&
    isEntityType(value["type"]) &&
    isString(value["value"]) &&
    typeof value["person"] === "boolean" &&
    isString(value["admiralty"]) &&
    isNumber(value["confidence"]) &&
    (value["note"] === null || isString(value["note"]))
  );
}

function isImportRelationship(value: unknown): value is ImportRelationship {
  return (
    isRecord(value) &&
    isString(value["type"]) &&
    isString(value["source_key"]) &&
    isString(value["target_key"])
  );
}

function isSummary(value: unknown): value is ImportSummary {
  return (
    isRecord(value) &&
    isRecord(value["skipped"]) &&
    Object.values(value["skipped"]).every(isNumber) &&
    isNumber(value["unreadable"]) &&
    isNumber(value["person_skipped"]) &&
    isNumber(value["redacted"]) &&
    typeof value["truncated"] === "boolean"
  );
}

export function isStixImport(value: unknown): value is StixImport {
  return (
    isRecord(value) &&
    isString(value["id"]) &&
    isString(value["name"]) &&
    isString(value["sha256"]) &&
    isString(value["created_at"]) &&
    (value["applied_at"] === null || isString(value["applied_at"])) &&
    Array.isArray(value["entities"]) &&
    value["entities"].every(isImportEntity) &&
    Array.isArray(value["relationships"]) &&
    value["relationships"].every(isImportRelationship) &&
    isSummary(value["summary"]) &&
    isNullableNumber(value["entities_added"]) &&
    isNullableNumber(value["relationships_added"])
  );
}

function expectImport(body: unknown, status: number): StixImport {
  if (!isStixImport(body)) throw new UnexpectedResponseError(status);
  return body;
}

const imports = (caseId: string) => `/cases/${encodeURIComponent(caseId)}/stix-imports`;

/** POST: read the bundle and get back what it holds (nothing is added yet). */
export async function uploadStixBundle(
  caseId: string,
  file: File,
  options: CallOptions = {},
): Promise<StixImport> {
  const query = new URLSearchParams({ filename: file.name });
  const body = await apiRequest(`${imports(caseId)}?${query.toString()}`, {
    timeoutMs: 120_000,
    ...options,
    method: "POST",
    rawBody: file,
  });
  return expectImport(body, 201);
}

/** POST …/apply: add the chosen entities and the relationships between them. */
export async function applyStixImport(
  caseId: string,
  importId: string,
  keys: readonly string[],
  options: CallOptions = {},
): Promise<StixImport> {
  const body = await apiRequest(`${imports(caseId)}/${encodeURIComponent(importId)}/apply`, {
    timeoutMs: 120_000,
    ...options,
    method: "POST",
    body: { keys },
  });
  return expectImport(body, 200);
}

/** The relationships whose two ends are both chosen. */
export function relationshipsBetween(
  stixImport: StixImport,
  chosen: ReadonlySet<string>,
): ImportRelationship[] {
  return stixImport.relationships.filter(
    (link) => chosen.has(link.source_key) && chosen.has(link.target_key),
  );
}
