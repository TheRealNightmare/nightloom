/**
 * Typed calls for patterns (`/patterns`): playbooks of steps, each running
 * Shuttles on what came before. Types mirror `PatternOut` in
 * apps/api/src/nightloom_api/scans/schemas.py. A pattern is run with
 * `createRun(caseId, { pattern_id, entity_keys })` (see ./scans).
 *
 * `POST`/`PATCH` answer `422` (bad steps, with a plain message), `409` (name
 * taken, or 50 patterns already) and `403` (not yours, or built in).
 */
import { apiRequest, UnexpectedResponseError, type ApiRequestOptions } from "./client";
import { isEntityType, type EntityType } from "../domain/entities";

type CallOptions = Pick<ApiRequestOptions, "signal" | "fetchImpl" | "timeoutMs">;

/** What a step runs on. */
export const STEP_INPUTS = ["start", "previous", "found"] as const;
export type StepInput = (typeof STEP_INPUTS)[number];

export interface PatternStep {
  shuttles: string[];
  on: StepInput;
  /** Only entities of these types; empty: every type one of its Shuttles takes. */
  types: EntityType[];
}

/** Mirrors `PatternOut`. */
export interface Pattern {
  /** A built-in pattern's slug, or a saved one's UUID. */
  id: string;
  name: string;
  description: string;
  steps: PatternStep[];
  built_in: boolean;
  shared: boolean;
  owner_id: string | null;
  owner_name: string | null;
  /** The caller's own (they may change it). */
  mine: boolean;
  /** What its first step can start on. */
  input_types: EntityType[];
  missing_shuttles: string[];
  updated_at: string | null;
}

/** The API's limits. */
export const MAX_STEPS = 5;
export const MAX_PATTERN_JOBS = 200;
export const MAX_STEP_ENTITIES = 100;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const isString = (value: unknown): value is string => typeof value === "string";
const isStrings = (value: unknown): value is string[] =>
  Array.isArray(value) && value.every(isString);
const isTypes = (value: unknown): value is EntityType[] =>
  Array.isArray(value) && value.every((item) => isString(item) && isEntityType(item));
const orNull = (value: unknown) => value === null || isString(value);

function isStep(value: unknown): value is PatternStep {
  return (
    isRecord(value) &&
    isStrings(value["shuttles"]) &&
    (STEP_INPUTS as readonly unknown[]).includes(value["on"]) &&
    isTypes(value["types"])
  );
}

export function isPattern(value: unknown): value is Pattern {
  return (
    isRecord(value) &&
    isString(value["id"]) &&
    isString(value["name"]) &&
    isString(value["description"]) &&
    Array.isArray(value["steps"]) &&
    value["steps"].every(isStep) &&
    typeof value["built_in"] === "boolean" &&
    typeof value["shared"] === "boolean" &&
    typeof value["mine"] === "boolean" &&
    orNull(value["owner_id"]) &&
    orNull(value["owner_name"]) &&
    isTypes(value["input_types"]) &&
    isStrings(value["missing_shuttles"]) &&
    orNull(value["updated_at"])
  );
}

function expectPattern(value: unknown): Pattern {
  if (!isPattern(value)) throw new UnexpectedResponseError(200);
  return value;
}

const patternPath = (id: string) => `/patterns/${encodeURIComponent(id)}`;

/** GET /patterns: built-in ones first, then your own and shared ones. */
export async function listPatterns(options: CallOptions = {}): Promise<Pattern[]> {
  const body = await apiRequest("/patterns", options);
  if (!Array.isArray(body) || !body.every(isPattern)) throw new UnexpectedResponseError(200);
  return body;
}

let patternList: Promise<Pattern[]> | null = null;

/** {@link listPatterns}, fetched once per page load (again after a failure or a change). */
export function getPatterns(): Promise<Pattern[]> {
  if (patternList === null) {
    const request = listPatterns();
    patternList = request;
    request.catch(() => {
      if (patternList === request) patternList = null;
    });
  }
  return patternList;
}

/** Forgets the fetched patterns (after a change; tests). */
export function resetPatternCache(): void {
  patternList = null;
}

export interface PatternInput {
  name: string;
  description: string;
  steps: PatternStep[];
  shared: boolean;
}

/** POST /patterns (analysts and admins). */
export async function createPattern(
  input: PatternInput,
  options: CallOptions = {},
): Promise<Pattern> {
  const body = await apiRequest("/patterns", { ...options, method: "POST", body: input });
  resetPatternCache();
  return expectPattern(body);
}

/** PATCH /patterns/{id} (your own). */
export async function updatePattern(
  id: string,
  changes: Partial<PatternInput>,
  options: CallOptions = {},
): Promise<Pattern> {
  const body = await apiRequest(patternPath(id), { ...options, method: "PATCH", body: changes });
  resetPatternCache();
  return expectPattern(body);
}

/** DELETE /patterns/{id} (your own; admins also a shared one). */
export async function deletePattern(id: string, options: CallOptions = {}): Promise<void> {
  await apiRequest(patternPath(id), { ...options, method: "DELETE" });
  resetPatternCache();
}
