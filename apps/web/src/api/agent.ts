/**
 * The AI agent (`/cases/{id}/agent/conversations`): each member's own
 * conversations about a case. Types mirror apps/api/src/nightloom_api/ai/schemas.py.
 *
 * Asking answers `202` with the conversation, the question and a queued
 * answer; poll the conversation for the outcome. Proposals never run by
 * themselves: run one through the job or run endpoints, then mark it
 * `started` (or `dismissed`). Refusals (`409`: no provider or model, local
 * models only, an answer still pending, a long conversation; `503`: AI not set
 * up) carry a user-safe `detail`.
 */
import { apiRequest, UnexpectedResponseError, type ApiRequestOptions } from "./client";

type CallOptions = Pick<ApiRequestOptions, "signal" | "fetchImpl" | "timeoutMs">;

/** The API's limit on a question's length. */
export const MAX_QUESTION_CHARS = 2000;

export type ProposalStatus = "proposed" | "started" | "dismissed";

/** Mirrors `ProposalOut`. */
export interface AgentProposal {
  kind: "shuttle" | "profile";
  /** The Shuttle's name, or the profile's ID. */
  name: string;
  title: string;
  /** Entity keys, all of a type the lookup accepts. */
  entities: string[];
  values: string[];
  reason: string;
  status: ProposalStatus;
}

/** Mirrors `AgentMessageOut`. */
export interface AgentMessage {
  id: string;
  role: "user" | "assistant";
  status: "queued" | "running" | "done" | "failed";
  content: string | null;
  error: string | null;
  proposals: AgentProposal[];
  preset_title: string | null;
  model: string | null;
  local: boolean;
  entities_sent: number;
  person_skipped: number;
  truncated: boolean;
  created_at: string;
  finished_at: string | null;
}

export interface ConversationSummary {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface Conversation extends ConversationSummary {
  messages: AgentMessage[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const isString = (value: unknown): value is string => typeof value === "string";
const isNullableString = (value: unknown): value is string | null =>
  value === null || isString(value);
const isCount = (value: unknown): value is number =>
  typeof value === "number" && Number.isInteger(value) && value >= 0;
const isStringList = (value: unknown): value is string[] =>
  Array.isArray(value) && value.every(isString);

function isProposal(value: unknown): value is AgentProposal {
  return (
    isRecord(value) &&
    (value["kind"] === "shuttle" || value["kind"] === "profile") &&
    isString(value["name"]) &&
    isString(value["title"]) &&
    isStringList(value["entities"]) &&
    isStringList(value["values"]) &&
    isString(value["reason"]) &&
    ["proposed", "started", "dismissed"].includes(value["status"] as string)
  );
}

export function isAgentMessage(value: unknown): value is AgentMessage {
  return (
    isRecord(value) &&
    isString(value["id"]) &&
    (value["role"] === "user" || value["role"] === "assistant") &&
    ["queued", "running", "done", "failed"].includes(value["status"] as string) &&
    isNullableString(value["content"]) &&
    isNullableString(value["error"]) &&
    Array.isArray(value["proposals"]) &&
    value["proposals"].every(isProposal) &&
    isNullableString(value["preset_title"]) &&
    isNullableString(value["model"]) &&
    typeof value["local"] === "boolean" &&
    isCount(value["entities_sent"]) &&
    isCount(value["person_skipped"]) &&
    typeof value["truncated"] === "boolean" &&
    isString(value["created_at"]) &&
    isNullableString(value["finished_at"])
  );
}

function isSummary(value: unknown): value is ConversationSummary {
  return (
    isRecord(value) &&
    isString(value["id"]) &&
    isString(value["title"]) &&
    isString(value["created_at"]) &&
    isString(value["updated_at"])
  );
}

function expectConversation(body: unknown, status = 200): Conversation {
  if (
    !isSummary(body) ||
    !isRecord(body) ||
    !Array.isArray(body["messages"]) ||
    !body["messages"].every(isAgentMessage)
  ) {
    throw new UnexpectedResponseError(status);
  }
  return body as unknown as Conversation;
}

const base = (caseId: string) => `/cases/${encodeURIComponent(caseId)}/agent/conversations`;
const one = (caseId: string, id: string) => `${base(caseId)}/${encodeURIComponent(id)}`;

/** GET …/conversations: yours, most recent first. */
export async function listConversations(
  caseId: string,
  options: CallOptions = {},
): Promise<ConversationSummary[]> {
  const body = await apiRequest(base(caseId), options);
  if (!isRecord(body) || !Array.isArray(body["items"]) || !body["items"].every(isSummary)) {
    throw new UnexpectedResponseError(200);
  }
  return body["items"];
}

export async function getConversation(
  caseId: string,
  id: string,
  options: CallOptions = {},
): Promise<Conversation> {
  return expectConversation(await apiRequest(one(caseId, id), options));
}

/** Starts a conversation (`conversationId` null) or asks a follow-up question. */
export async function askAgent(
  caseId: string,
  conversationId: string | null,
  question: string,
  providerId: string | null,
  options: CallOptions = {},
): Promise<Conversation> {
  const path = conversationId === null ? base(caseId) : `${one(caseId, conversationId)}/messages`;
  const body = await apiRequest(path, {
    ...options,
    method: "POST",
    body: providerId === null ? { question } : { question, provider_id: providerId },
  });
  return expectConversation(body, 202);
}

export async function deleteConversation(
  caseId: string,
  id: string,
  options: CallOptions = {},
): Promise<void> {
  await apiRequest(one(caseId, id), { ...options, method: "DELETE" });
}

/** PATCH …/proposals/{index}: you ran it, or dismissed it. */
export async function setProposalStatus(
  caseId: string,
  conversationId: string,
  messageId: string,
  index: number,
  status: "started" | "dismissed",
  options: CallOptions = {},
): Promise<AgentMessage> {
  const path = `${one(caseId, conversationId)}/messages/${encodeURIComponent(messageId)}/proposals/${String(index)}`;
  const body = await apiRequest(path, { ...options, method: "PATCH", body: { status } });
  if (!isAgentMessage(body)) throw new UnexpectedResponseError(200);
  return body;
}
