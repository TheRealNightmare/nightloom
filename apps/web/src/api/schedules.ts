/**
 * Typed calls for scheduled profile runs (`/cases/{id}/scan-schedules`).
 * Types mirror `ScheduleOut` and its parts in
 * apps/api/src/nightloom_api/scans/schemas.py; the routes are in
 * apps/api/src/nightloom_api/routers/schedules.py.
 *
 * Creating answers `409` (case not open, or already 10 in the case) and `422`
 * (unknown profile, an entity not in the graph), each with a user-safe `detail`.
 */
import { apiRequest, UnexpectedResponseError, type ApiRequestOptions } from "./client";
import { CHANGE_KINDS, type ChangeCounts } from "./changes";
import { isRunStatus, type RunStatus } from "./scans";

type CallOptions = Pick<ApiRequestOptions, "signal" | "fetchImpl" | "timeoutMs">;

export const SCHEDULE_EVERY = ["daily", "weekly"] as const;
export type ScheduleEvery = (typeof SCHEDULE_EVERY)[number];

/** A case may have at most this many (the API's limit). */
export const MAX_SCHEDULES = 10;

/** Why a due schedule started no run (see schedules.PROBLEMS in the API). */
export type ScheduleProblem =
  | "case_closed"
  | "owner_cannot_run"
  | "profile_missing"
  | "nothing_to_run"
  | "too_many_jobs"
  | "run_limit";

/** Mirrors `ScheduleRun`. */
export interface ScheduleRun {
  id: string;
  status: RunStatus;
  created_at: string;
  finished_at: string | null;
  changes: ChangeCounts;
}

/** Mirrors `ScheduleOut`. */
export interface ScanSchedule {
  id: string;
  profile_id: string;
  profile_name: string;
  entity_keys: string[];
  every: ScheduleEvery;
  enabled: boolean;
  created_by: string | null;
  created_at: string;
  next_run_at: string;
  last_attempt_at: string | null;
  /** A ScheduleProblem, or text this build does not know yet. */
  last_problem: string | null;
  last_run: ScheduleRun | null;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const isString = (value: unknown): value is string => typeof value === "string";
const isNullableString = (value: unknown): value is string | null =>
  value === null || isString(value);
const isCount = (value: unknown): value is number =>
  typeof value === "number" && Number.isInteger(value) && value >= 0;

export function isScheduleEvery(value: unknown): value is ScheduleEvery {
  return isString(value) && (SCHEDULE_EVERY as readonly string[]).includes(value);
}

function isScheduleRun(value: unknown): value is ScheduleRun {
  return (
    isRecord(value) &&
    isString(value["id"]) &&
    isRunStatus(value["status"]) &&
    isString(value["created_at"]) &&
    isNullableString(value["finished_at"]) &&
    isRecord(value["changes"]) &&
    CHANGE_KINDS.every((kind) => isCount((value["changes"] as Record<string, unknown>)[kind]))
  );
}

export function isScanSchedule(value: unknown): value is ScanSchedule {
  return (
    isRecord(value) &&
    ["id", "profile_id", "profile_name", "created_at", "next_run_at"].every((key) =>
      isString(value[key]),
    ) &&
    Array.isArray(value["entity_keys"]) &&
    value["entity_keys"].every(isString) &&
    isScheduleEvery(value["every"]) &&
    typeof value["enabled"] === "boolean" &&
    ["created_by", "last_attempt_at", "last_problem"].every((key) =>
      isNullableString(value[key]),
    ) &&
    (value["last_run"] === null || isScheduleRun(value["last_run"]))
  );
}

function expect(value: unknown): ScanSchedule {
  if (!isScanSchedule(value)) throw new UnexpectedResponseError(200);
  return value;
}

const schedulesPath = (caseId: string) => `/cases/${encodeURIComponent(caseId)}/scan-schedules`;

/** GET /cases/{id}/scan-schedules (members): oldest first. */
export async function listSchedules(
  caseId: string,
  options: CallOptions = {},
): Promise<ScanSchedule[]> {
  const body = await apiRequest(schedulesPath(caseId), options);
  if (!isRecord(body) || !Array.isArray(body["items"]) || !body["items"].every(isScanSchedule)) {
    throw new UnexpectedResponseError(200);
  }
  return body["items"];
}

/** POST /cases/{id}/scan-schedules (owners, open case): its first run starts within a minute. */
export async function createSchedule(
  caseId: string,
  body: { profile_id: string; entity_keys: string[]; every: ScheduleEvery },
  options: CallOptions = {},
): Promise<ScanSchedule> {
  return expect(await apiRequest(schedulesPath(caseId), { ...options, method: "POST", body }));
}

/** PATCH …/{schedule_id} (owners): pause or resume. */
export async function setScheduleEnabled(
  caseId: string,
  id: string,
  enabled: boolean,
  options: CallOptions = {},
): Promise<ScanSchedule> {
  return expect(
    await apiRequest(`${schedulesPath(caseId)}/${encodeURIComponent(id)}`, {
      ...options,
      method: "PATCH",
      body: { enabled },
    }),
  );
}

/** DELETE …/{schedule_id} (owners): the runs it started stay. */
export async function deleteSchedule(
  caseId: string,
  id: string,
  options: CallOptions = {},
): Promise<void> {
  await apiRequest(`${schedulesPath(caseId)}/${encodeURIComponent(id)}`, {
    ...options,
    method: "DELETE",
  });
}
