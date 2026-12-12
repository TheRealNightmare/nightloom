/**
 * Typed calls for the signed-in user's own AI providers (`/me/ai-providers`).
 * Types mirror apps/api/src/nightloom_api/ai/schemas.py; the routes are in
 * apps/api/src/nightloom_api/routers/ai.py.
 *
 * A key is sent once (adding a provider, or replacing its key) and never comes
 * back: the API answers with a hint (`sk-…a91f`). Adding answers `422` (an
 * unknown preset, a missing key, an address that is not allowed), `409` (10
 * already) and `503` (AI providers not set up on this instance), each with a
 * user-safe `detail`.
 */
import { apiRequest, UnexpectedResponseError, type ApiRequestOptions } from "./client";

type CallOptions = Pick<ApiRequestOptions, "signal" | "fetchImpl" | "timeoutMs">;

/** A user may keep at most this many (the API's limit). */
export const MAX_AI_PROVIDERS = 10;

export const TEST_STATUSES = ["untested", "testing", "ok", "failed"] as const;
export type TestStatus = (typeof TEST_STATUSES)[number];

/** Mirrors `PresetOut`. */
export interface AiPreset {
  slug: string;
  title: string;
  needs_key: boolean;
  /** Null: the user gives it ("custom"), or picks one of `local_urls` ("local"). */
  base_url: string | null;
  /** Where to get a key. */
  key_help: string | null;
}

/** Mirrors `PresetList`. */
export interface AiPresets {
  items: AiPreset[];
  /** The operator's local model servers (for the "local" preset). */
  local_urls: string[];
  /** False: the instance has no NIGHTLOOM_AI_SECRET; nothing can be added. */
  enabled: boolean;
}

/** Mirrors `ProviderOut`. */
export interface AiProvider {
  id: string;
  preset: string;
  preset_title: string;
  label: string;
  base_url: string;
  local: boolean;
  /** "sk-…a91f", or null when no key is stored. */
  key_hint: string | null;
  model: string | null;
  is_default: boolean;
  test_status: TestStatus;
  tested_at: string | null;
  test_message: string | null;
  models: string[];
  created_at: string;
}

export interface NewAiProvider {
  preset: string;
  label?: string;
  base_url?: string;
  api_key?: string;
}

export interface AiProviderChange {
  label?: string;
  model?: string;
  is_default?: true;
  api_key?: string;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const isString = (value: unknown): value is string => typeof value === "string";
const isNullableString = (value: unknown): value is string | null =>
  value === null || isString(value);
const isStrings = (value: unknown): value is string[] =>
  Array.isArray(value) && value.every(isString);

function isPreset(value: unknown): value is AiPreset {
  return (
    isRecord(value) &&
    isString(value["slug"]) &&
    isString(value["title"]) &&
    typeof value["needs_key"] === "boolean" &&
    isNullableString(value["base_url"]) &&
    isNullableString(value["key_help"])
  );
}

export function isAiProvider(value: unknown): value is AiProvider {
  return (
    isRecord(value) &&
    ["id", "preset", "preset_title", "label", "base_url", "created_at"].every((key) =>
      isString(value[key]),
    ) &&
    typeof value["local"] === "boolean" &&
    typeof value["is_default"] === "boolean" &&
    ["key_hint", "model", "tested_at", "test_message"].every((key) =>
      isNullableString(value[key]),
    ) &&
    (TEST_STATUSES as readonly unknown[]).includes(value["test_status"]) &&
    isStrings(value["models"])
  );
}

function expect(value: unknown): AiProvider {
  if (!isAiProvider(value)) throw new UnexpectedResponseError(200);
  return value;
}

const PATH = "/me/ai-providers";
const providerPath = (id: string) => `${PATH}/${encodeURIComponent(id)}`;

/** GET /me/ai-providers/presets. */
export async function getAiPresets(options: CallOptions = {}): Promise<AiPresets> {
  const body = await apiRequest(`${PATH}/presets`, options);
  if (
    !isRecord(body) ||
    !Array.isArray(body["items"]) ||
    !body["items"].every(isPreset) ||
    !isStrings(body["local_urls"]) ||
    typeof body["enabled"] !== "boolean"
  ) {
    throw new UnexpectedResponseError(200);
  }
  return { items: body["items"], local_urls: body["local_urls"], enabled: body["enabled"] };
}

/** GET /me/ai-providers: oldest first. */
export async function listAiProviders(options: CallOptions = {}): Promise<AiProvider[]> {
  const body = await apiRequest(PATH, options);
  if (!isRecord(body) || !Array.isArray(body["items"]) || !body["items"].every(isAiProvider)) {
    throw new UnexpectedResponseError(200);
  }
  return body["items"];
}

/** POST /me/ai-providers. */
export async function addAiProvider(
  body: NewAiProvider,
  options: CallOptions = {},
): Promise<AiProvider> {
  return expect(await apiRequest(PATH, { ...options, method: "POST", body }));
}

/** PATCH /me/ai-providers/{id}: a new key resets it to untested. */
export async function changeAiProvider(
  id: string,
  body: AiProviderChange,
  options: CallOptions = {},
): Promise<AiProvider> {
  return expect(await apiRequest(providerPath(id), { ...options, method: "PATCH", body }));
}

/** DELETE /me/ai-providers/{id}. */
export async function removeAiProvider(id: string, options: CallOptions = {}): Promise<void> {
  await apiRequest(providerPath(id), { ...options, method: "DELETE" });
}

/** POST /me/ai-providers/{id}/test: answers at once ("testing"); poll the list. */
export async function testAiProvider(id: string, options: CallOptions = {}): Promise<AiProvider> {
  return expect(await apiRequest(`${providerPath(id)}/test`, { ...options, method: "POST" }));
}
