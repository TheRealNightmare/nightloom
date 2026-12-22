/**
 * Typed calls for MISP servers (admins) and pushes of a case (owners). Types
 * mirror apps/api/src/nightloom_api/misp/schemas.py; routes are in
 * apps/api/src/nightloom_api/routers/misp.py.
 */
import { apiRequest, UnexpectedResponseError, type ApiRequestOptions } from "./client";

type CallOptions = Pick<ApiRequestOptions, "signal" | "timeoutMs" | "fetchImpl">;

export const TEST_STATUSES = ["untested", "testing", "ok", "failed"] as const;
export type TestStatus = (typeof TEST_STATUSES)[number];
export const PUSH_STATUSES = ["queued", "running", "done", "failed"] as const;
export type PushStatus = (typeof PUSH_STATUSES)[number];

/** Mirrors `ServerOut`: never the key, only a hint of it. */
export interface MispServer {
  id: string;
  name: string;
  url: string;
  key_hint: string;
  verify_tls: boolean;
  test_status: TestStatus;
  /** Why the last test failed ("http_403", "tls", "not_misp", ...). */
  test_error: string | null;
  /** The MISP version the last good test read. */
  version: string | null;
  tested_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface MispServerList {
  items: MispServer[];
  /** Whether NIGHTLOOM_AI_SECRET is set: without it no key can be kept. */
  ready: boolean;
}

/** Mirrors `PushOut`. */
export interface MispPush {
  id: string;
  server_id: string | null;
  server_name: string;
  requested_by: string | null;
  include_person_data: boolean;
  status: PushStatus;
  action: "added" | "updated" | null;
  event_uuid: string | null;
  attributes: number | null;
  error: string | null;
  /** The event on the MISP server, when it is known. */
  link: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface ServerChoice {
  id: string;
  name: string;
}

export interface MispPushList {
  items: MispPush[];
  servers: ServerChoice[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const isString = (value: unknown): value is string => typeof value === "string";
const orNull = (value: unknown) => value === null || isString(value);
const isCount = (value: unknown): value is number =>
  typeof value === "number" && Number.isInteger(value) && value >= 0;

export function isMispServer(value: unknown): value is MispServer {
  return (
    isRecord(value) &&
    isString(value["id"]) &&
    isString(value["name"]) &&
    isString(value["url"]) &&
    isString(value["key_hint"]) &&
    typeof value["verify_tls"] === "boolean" &&
    (TEST_STATUSES as readonly unknown[]).includes(value["test_status"]) &&
    orNull(value["test_error"]) &&
    orNull(value["version"]) &&
    orNull(value["tested_at"]) &&
    isString(value["created_at"]) &&
    isString(value["updated_at"])
  );
}

export function isMispPush(value: unknown): value is MispPush {
  return (
    isRecord(value) &&
    isString(value["id"]) &&
    orNull(value["server_id"]) &&
    isString(value["server_name"]) &&
    orNull(value["requested_by"]) &&
    typeof value["include_person_data"] === "boolean" &&
    (PUSH_STATUSES as readonly unknown[]).includes(value["status"]) &&
    (value["action"] === null || value["action"] === "added" || value["action"] === "updated") &&
    orNull(value["event_uuid"]) &&
    (value["attributes"] === null || isCount(value["attributes"])) &&
    orNull(value["error"]) &&
    orNull(value["link"]) &&
    isString(value["created_at"]) &&
    orNull(value["finished_at"])
  );
}

const isChoice = (value: unknown): value is ServerChoice =>
  isRecord(value) && isString(value["id"]) && isString(value["name"]);

function server(body: unknown): MispServer {
  if (!isMispServer(body)) throw new UnexpectedResponseError(200);
  return body;
}

const SERVERS = "/admin/misp-servers";
const oneServer = (id: string) => `${SERVERS}/${encodeURIComponent(id)}`;
const pushes = (caseId: string) => `/cases/${encodeURIComponent(caseId)}/misp-pushes`;

/** GET /admin/misp-servers. */
export async function listMispServers(options: CallOptions = {}): Promise<MispServerList> {
  const body = await apiRequest(SERVERS, options);
  if (
    !isRecord(body) ||
    !Array.isArray(body["items"]) ||
    !body["items"].every(isMispServer) ||
    typeof body["ready"] !== "boolean"
  ) {
    throw new UnexpectedResponseError(200);
  }
  return body as unknown as MispServerList;
}

export interface MispServerInput {
  name: string;
  url: string;
  api_key: string;
  verify_tls: boolean;
}

/** POST /admin/misp-servers: connected, and tested at once. */
export async function addMispServer(
  input: MispServerInput,
  options: CallOptions = {},
): Promise<MispServer> {
  return server(await apiRequest(SERVERS, { ...options, method: "POST", body: input }));
}

/** PATCH /admin/misp-servers/{id}: leave `api_key` out to keep the stored key. */
export async function updateMispServer(
  id: string,
  changes: Partial<MispServerInput>,
  options: CallOptions = {},
): Promise<MispServer> {
  return server(await apiRequest(oneServer(id), { ...options, method: "PATCH", body: changes }));
}

/** POST /admin/misp-servers/{id}/test. */
export async function testMispServer(id: string, options: CallOptions = {}): Promise<MispServer> {
  return server(await apiRequest(`${oneServer(id)}/test`, { ...options, method: "POST" }));
}

/** DELETE /admin/misp-servers/{id}. */
export async function deleteMispServer(id: string, options: CallOptions = {}): Promise<void> {
  await apiRequest(oneServer(id), { ...options, method: "DELETE" });
}

/** GET /cases/{id}/misp-pushes: the newest pushes, and the servers to push to. */
export async function listMispPushes(
  caseId: string,
  options: CallOptions = {},
): Promise<MispPushList> {
  const body = await apiRequest(pushes(caseId), options);
  if (
    !isRecord(body) ||
    !Array.isArray(body["items"]) ||
    !body["items"].every(isMispPush) ||
    !Array.isArray(body["servers"]) ||
    !body["servers"].every(isChoice)
  ) {
    throw new UnexpectedResponseError(200);
  }
  return body as unknown as MispPushList;
}

export interface MispPushInput {
  server_id: string;
  include_person_data: boolean;
  reason?: string;
}

/** POST /cases/{id}/misp-pushes: queued; the worker sends it. */
export async function pushToMisp(
  caseId: string,
  input: MispPushInput,
  options: CallOptions = {},
): Promise<MispPush> {
  const body = await apiRequest(pushes(caseId), { ...options, method: "POST", body: input });
  if (!isMispPush(body)) throw new UnexpectedResponseError(202);
  return body;
}
