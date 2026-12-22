/**
 * Typed calls for OpenCTI servers (admins) and pushes of a case (owners). Types
 * mirror apps/api/src/nightloom_api/opencti/schemas.py; routes are in
 * apps/api/src/nightloom_api/routers/opencti.py. Statuses are shared with MISP.
 */
import { apiRequest, UnexpectedResponseError, type ApiRequestOptions } from "./client";

type CallOptions = Pick<ApiRequestOptions, "signal" | "timeoutMs" | "fetchImpl">;

import {
  PUSH_STATUSES,
  TEST_STATUSES,
  type PushStatus,
  type ServerChoice,
  type TestStatus,
} from "./misp";

export type { ServerChoice };

/** Mirrors `ServerOut`: never the key, only a hint of it. */
export interface OpenctiServer {
  id: string;
  name: string;
  url: string;
  key_hint: string;
  verify_tls: boolean;
  test_status: TestStatus;
  /** Why the last test failed ("unauthorized", "tls", "not_opencti", ...). */
  test_error: string | null;
  /** The OpenCTI version the last good test read. */
  version: string | null;
  tested_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface OpenctiServerList {
  items: OpenctiServer[];
  /** Whether NIGHTLOOM_AI_SECRET is set: without it no key can be kept. */
  ready: boolean;
}

/** Mirrors `PushOut`. */
export interface OpenctiPush {
  id: string;
  server_id: string | null;
  server_name: string;
  requested_by: string | null;
  include_person_data: boolean;
  status: PushStatus;
  /** The file OpenCTI keeps for the import, and how many STIX objects it holds. */
  file_id: string | null;
  objects: number | null;
  error: string | null;
  /** OpenCTI's list of uploaded files and their imports. */
  link: string | null;
  created_at: string;
  finished_at: string | null;
}

export interface OpenctiPushList {
  items: OpenctiPush[];
  servers: ServerChoice[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const isString = (value: unknown): value is string => typeof value === "string";
const orNull = (value: unknown) => value === null || isString(value);
const isCount = (value: unknown): value is number =>
  typeof value === "number" && Number.isInteger(value) && value >= 0;

export function isOpenctiServer(value: unknown): value is OpenctiServer {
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

export function isOpenctiPush(value: unknown): value is OpenctiPush {
  return (
    isRecord(value) &&
    isString(value["id"]) &&
    orNull(value["server_id"]) &&
    isString(value["server_name"]) &&
    orNull(value["requested_by"]) &&
    typeof value["include_person_data"] === "boolean" &&
    (PUSH_STATUSES as readonly unknown[]).includes(value["status"]) &&
    orNull(value["file_id"]) &&
    (value["objects"] === null || isCount(value["objects"])) &&
    orNull(value["error"]) &&
    orNull(value["link"]) &&
    isString(value["created_at"]) &&
    orNull(value["finished_at"])
  );
}

const isChoice = (value: unknown): value is ServerChoice =>
  isRecord(value) && isString(value["id"]) && isString(value["name"]);

function server(body: unknown): OpenctiServer {
  if (!isOpenctiServer(body)) throw new UnexpectedResponseError(200);
  return body;
}

const SERVERS = "/admin/opencti-servers";
const oneServer = (id: string) => `${SERVERS}/${encodeURIComponent(id)}`;
const pushes = (caseId: string) => `/cases/${encodeURIComponent(caseId)}/opencti-pushes`;

/** GET /admin/opencti-servers. */
export async function listOpenctiServers(options: CallOptions = {}): Promise<OpenctiServerList> {
  const body = await apiRequest(SERVERS, options);
  if (
    !isRecord(body) ||
    !Array.isArray(body["items"]) ||
    !body["items"].every(isOpenctiServer) ||
    typeof body["ready"] !== "boolean"
  ) {
    throw new UnexpectedResponseError(200);
  }
  return body as unknown as OpenctiServerList;
}

export interface OpenctiServerInput {
  name: string;
  url: string;
  api_key: string;
  verify_tls: boolean;
}

/** POST /admin/opencti-servers: connected, and tested at once. */
export async function addOpenctiServer(
  input: OpenctiServerInput,
  options: CallOptions = {},
): Promise<OpenctiServer> {
  return server(await apiRequest(SERVERS, { ...options, method: "POST", body: input }));
}

/** PATCH /admin/opencti-servers/{id}: leave `api_key` out to keep the stored key. */
export async function updateOpenctiServer(
  id: string,
  changes: Partial<OpenctiServerInput>,
  options: CallOptions = {},
): Promise<OpenctiServer> {
  return server(await apiRequest(oneServer(id), { ...options, method: "PATCH", body: changes }));
}

/** POST /admin/opencti-servers/{id}/test. */
export async function testOpenctiServer(
  id: string,
  options: CallOptions = {},
): Promise<OpenctiServer> {
  return server(await apiRequest(`${oneServer(id)}/test`, { ...options, method: "POST" }));
}

/** DELETE /admin/opencti-servers/{id}. */
export async function deleteOpenctiServer(id: string, options: CallOptions = {}): Promise<void> {
  await apiRequest(oneServer(id), { ...options, method: "DELETE" });
}

/** GET /cases/{id}/opencti-pushes: the newest pushes, and the servers to push to. */
export async function listOpenctiPushes(
  caseId: string,
  options: CallOptions = {},
): Promise<OpenctiPushList> {
  const body = await apiRequest(pushes(caseId), options);
  if (
    !isRecord(body) ||
    !Array.isArray(body["items"]) ||
    !body["items"].every(isOpenctiPush) ||
    !Array.isArray(body["servers"]) ||
    !body["servers"].every(isChoice)
  ) {
    throw new UnexpectedResponseError(200);
  }
  return body as unknown as OpenctiPushList;
}

export interface OpenctiPushInput {
  server_id: string;
  include_person_data: boolean;
  reason?: string;
}

/** POST /cases/{id}/opencti-pushes: queued; the worker sends it. */
export async function pushToOpencti(
  caseId: string,
  input: OpenctiPushInput,
  options: CallOptions = {},
): Promise<OpenctiPush> {
  const body = await apiRequest(pushes(caseId), { ...options, method: "POST", body: input });
  if (!isOpenctiPush(body)) throw new UnexpectedResponseError(202);
  return body;
}
