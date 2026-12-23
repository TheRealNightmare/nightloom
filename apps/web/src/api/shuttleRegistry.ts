/**
 * Typed calls for Admin → Shuttles: installed Shuttles, approving third-party
 * ones, and the community index. Types mirror `ShuttlesOut` and its parts in
 * apps/api/src/nightloom_api/shuttle_registry/schemas.py; routes are in
 * apps/api/src/nightloom_api/routers/admin_shuttles.py.
 */
import { apiRequest, UnexpectedResponseError, type ApiRequestOptions } from "./client";
import { isShuttleInfo, type ShuttleInfo } from "./shuttles";

type CallOptions = Pick<ApiRequestOptions, "signal" | "timeoutMs" | "fetchImpl">;

export interface ShuttleApproval {
  /** The package version it was approved for. */
  version: string;
  reason: string;
  /** The approving admin's email; null once that account is gone. */
  approved_by: string | null;
  approved_at: string;
}

export interface InstalledShuttle {
  shuttle: ShuttleInfo;
  package: string | null;
  package_version: string | null;
  built_in: boolean;
  /** Built in, or enabled for the installed version. */
  usable: boolean;
  /** The last approval, even one for an older version. */
  approval: ShuttleApproval | null;
}

export interface ListedShuttle {
  name: string;
  package: string;
  version: string;
  summary: string;
  author: string;
  license: string;
  homepage: string;
  mode: string;
  accepts: string[];
  network: boolean;
  /** The version of the same package installed here, if any. */
  installed_version: string | null;
}

export type IndexStatus = "fetching" | "ok" | "failed";

export interface ShuttleIndexState {
  /** null: never read. */
  status: IndexStatus | null;
  /** The URL it was read from, or "uploaded". */
  source: string | null;
  error: string | null;
  updated_at: string | null;
  fetch_enabled: boolean;
  entries: ListedShuttle[];
}

export interface ShuttlesOverview {
  installed: InstalledShuttle[];
  index: ShuttleIndexState;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const isString = (value: unknown): value is string => typeof value === "string";
const isNullableString = (value: unknown): value is string | null =>
  value === null || isString(value);

function isApproval(value: unknown): value is ShuttleApproval {
  return (
    isRecord(value) &&
    isString(value["version"]) &&
    isString(value["reason"]) &&
    isNullableString(value["approved_by"]) &&
    isString(value["approved_at"])
  );
}

function isInstalled(value: unknown): value is InstalledShuttle {
  return (
    isRecord(value) &&
    isShuttleInfo(value["shuttle"]) &&
    isNullableString(value["package"]) &&
    isNullableString(value["package_version"]) &&
    typeof value["built_in"] === "boolean" &&
    typeof value["usable"] === "boolean" &&
    (value["approval"] === null || isApproval(value["approval"]))
  );
}

function isListed(value: unknown): value is ListedShuttle {
  return (
    isRecord(value) &&
    ["name", "package", "version", "summary", "author", "license", "homepage", "mode"].every(
      (key) => isString(value[key]),
    ) &&
    Array.isArray(value["accepts"]) &&
    value["accepts"].every(isString) &&
    typeof value["network"] === "boolean" &&
    isNullableString(value["installed_version"])
  );
}

function isIndex(value: unknown): value is ShuttleIndexState {
  return (
    isRecord(value) &&
    (value["status"] === null ||
      value["status"] === "fetching" ||
      value["status"] === "ok" ||
      value["status"] === "failed") &&
    isNullableString(value["source"]) &&
    isNullableString(value["error"]) &&
    isNullableString(value["updated_at"]) &&
    typeof value["fetch_enabled"] === "boolean" &&
    Array.isArray(value["entries"]) &&
    value["entries"].every(isListed)
  );
}

export function isShuttlesOverview(value: unknown): value is ShuttlesOverview {
  return (
    isRecord(value) &&
    Array.isArray(value["installed"]) &&
    value["installed"].every(isInstalled) &&
    isIndex(value["index"])
  );
}

function overview(body: unknown, status = 200): ShuttlesOverview {
  if (!isShuttlesOverview(body)) throw new UnexpectedResponseError(status);
  return body;
}

const BASE = "/admin/shuttles";
const one = (name: string) => `${BASE}/${encodeURIComponent(name)}`;

/** GET /admin/shuttles (admins). */
export async function getShuttlesOverview(options: CallOptions = {}): Promise<ShuttlesOverview> {
  return overview(await apiRequest(BASE, options));
}

/** POST /admin/shuttles/{name}/approve: enable a third-party Shuttle's installed version. */
export async function approveShuttle(
  name: string,
  reason: string,
  options: CallOptions = {},
): Promise<ShuttlesOverview> {
  return overview(
    await apiRequest(`${one(name)}/approve`, { ...options, method: "POST", body: { reason } }),
  );
}

/** DELETE /admin/shuttles/{name}/approval: turn it off again. */
export async function revokeShuttle(name: string, options: CallOptions = {}): Promise<void> {
  await apiRequest(`${one(name)}/approval`, { ...options, method: "DELETE" });
}

/** POST /admin/shuttles/index/refresh: the worker reads the index again (202). */
export async function refreshShuttleIndex(options: CallOptions = {}): Promise<ShuttlesOverview> {
  return overview(await apiRequest(`${BASE}/index/refresh`, { ...options, method: "POST" }), 202);
}

/** PUT /admin/shuttles/index: replace the index with an uploaded copy of the file. */
export async function uploadShuttleIndex(
  file: Blob,
  options: CallOptions = {},
): Promise<ShuttlesOverview> {
  return overview(await apiRequest(`${BASE}/index`, { ...options, method: "PUT", rawBody: file }));
}

/** The Dockerfile that adds one listed Shuttle to the backend image. */
export function installDockerfile(entry: ListedShuttle, nightloomVersion: string): string {
  return [
    `FROM ghcr.io/therealnightmare/nightloom-backend:${nightloomVersion}`,
    "COPY --from=ghcr.io/astral-sh/uv:0.13.8 /uv /usr/local/bin/uv",
    "USER root",
    `RUN uv pip install --python /app/.venv/bin/python --no-cache ${entry.package}==${entry.version}`,
    "USER 10001:10001",
  ].join("\n");
}

/** Why the last fetch failed, in words. */
export function describeIndexError(code: string | null): string {
  switch (code) {
    case null:
      return "";
    case "queue_unavailable":
      return "the worker could not be reached";
    case "invalid":
      return "the file is not a valid index";
    case "not_public":
      return "the address is not public";
    case "too_large":
      return "the file is larger than 1 MB";
    case "timeout":
      return "the download timed out";
    case "not_configured":
      return "no https:// address is set";
    case "network":
      return "the download failed";
    default:
      return code.startsWith("http_") ? `the server answered ${code.slice(5)}` : code;
  }
}
