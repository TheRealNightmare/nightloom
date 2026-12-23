/**
 * Personal API tokens for the browser extension. Types mirror
 * apps/api/src/nightloom_api/routers/api_tokens.py.
 */
import { apiRequest, UnexpectedResponseError, type ApiRequestOptions } from "./client";

type CallOptions = Pick<ApiRequestOptions, "signal" | "timeoutMs" | "fetchImpl">;

export interface ApiToken {
  id: string;
  name: string;
  /** The token's first characters, to tell tokens apart. */
  prefix: string;
  created_at: string;
  expires_at: string;
  last_used_at: string | null;
}

export interface ApiTokenList {
  items: ApiToken[];
  max_tokens: number;
  lifetimes_days: number[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

export function isApiToken(value: unknown): value is ApiToken {
  return (
    isRecord(value) &&
    typeof value["id"] === "string" &&
    typeof value["name"] === "string" &&
    typeof value["prefix"] === "string" &&
    typeof value["created_at"] === "string" &&
    typeof value["expires_at"] === "string" &&
    (value["last_used_at"] === null || typeof value["last_used_at"] === "string")
  );
}

/** GET /api-tokens */
export async function listApiTokens(options: CallOptions = {}): Promise<ApiTokenList> {
  const body = await apiRequest("/api-tokens", options);
  if (
    !isRecord(body) ||
    !Array.isArray(body["items"]) ||
    !body["items"].every(isApiToken) ||
    typeof body["max_tokens"] !== "number" ||
    !Array.isArray(body["lifetimes_days"]) ||
    !body["lifetimes_days"].every((days) => typeof days === "number")
  ) {
    throw new UnexpectedResponseError(200);
  }
  return body as unknown as ApiTokenList;
}

/** POST /api-tokens: the token itself comes back this once. */
export async function createApiToken(
  name: string,
  days: number,
  options: CallOptions = {},
): Promise<{ token: string; item: ApiToken }> {
  const body = await apiRequest("/api-tokens", {
    ...options,
    method: "POST",
    body: { name, days },
  });
  if (!isRecord(body) || typeof body["token"] !== "string" || !isApiToken(body["item"])) {
    throw new UnexpectedResponseError(201);
  }
  return { token: body["token"], item: body["item"] };
}

/** DELETE /api-tokens/{id} */
export async function deleteApiToken(id: string, options: CallOptions = {}): Promise<void> {
  await apiRequest(`/api-tokens/${encodeURIComponent(id)}`, { ...options, method: "DELETE" });
}
