/**
 * Typed calls for comments on entities and the mentions inbox. Types mirror
 * apps/api/src/nightloom_api/comments/schemas.py; routes are in
 * apps/api/src/nightloom_api/routers/comments.py.
 */
import { apiRequest, UnexpectedResponseError, type ApiRequestOptions } from "./client";

type CallOptions = Pick<ApiRequestOptions, "signal" | "timeoutMs" | "fetchImpl">;

/** The longest comment the API takes. */
export const COMMENT_MAX_LENGTH = 4000;
/** The most members one comment can mention. */
export const MAX_MENTIONS = 20;

export interface CommentMember {
  user_id: string;
  display_name: string;
}

export interface Comment {
  id: string;
  author_id: string | null;
  /** Null once the author's account is deleted. */
  author_name: string | null;
  /** Empty once deleted. */
  body: string;
  mentions: CommentMember[];
  created_at: string;
  edited_at: string | null;
  deleted: boolean;
}

export interface CommentThread {
  id: string;
  entity_key: string;
  resolved: boolean;
  resolved_at: string | null;
  resolved_by_name: string | null;
  created_at: string;
  updated_at: string;
  comments: Comment[];
}

export interface ThreadList {
  /** Open threads first, then resolved; the most recently active first. */
  threads: CommentThread[];
  /** Who can be mentioned: the case's members. */
  members: CommentMember[];
  /** Editors and owners may write; viewers read. */
  can_comment: boolean;
  /** Owners may delete anyone's comment. */
  can_moderate: boolean;
}

export interface Mention {
  id: string;
  case_id: string;
  case_title: string;
  entity_key: string;
  thread_id: string;
  comment_id: string;
  author_name: string | null;
  excerpt: string;
  created_at: string;
  read_at: string | null;
}

export interface MentionList {
  items: Mention[];
  unread: number;
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
const isString = (value: unknown): value is string => typeof value === "string";
const orNull = (value: unknown) => value === null || isString(value);
const isCount = (value: unknown): value is number =>
  typeof value === "number" && Number.isInteger(value) && value >= 0;

export const isMember = (value: unknown): value is CommentMember =>
  isRecord(value) && isString(value["user_id"]) && isString(value["display_name"]);

export function isComment(value: unknown): value is Comment {
  return (
    isRecord(value) &&
    isString(value["id"]) &&
    orNull(value["author_id"]) &&
    orNull(value["author_name"]) &&
    isString(value["body"]) &&
    Array.isArray(value["mentions"]) &&
    value["mentions"].every(isMember) &&
    isString(value["created_at"]) &&
    orNull(value["edited_at"]) &&
    typeof value["deleted"] === "boolean"
  );
}

export function isThread(value: unknown): value is CommentThread {
  return (
    isRecord(value) &&
    isString(value["id"]) &&
    isString(value["entity_key"]) &&
    typeof value["resolved"] === "boolean" &&
    orNull(value["resolved_at"]) &&
    orNull(value["resolved_by_name"]) &&
    isString(value["created_at"]) &&
    isString(value["updated_at"]) &&
    Array.isArray(value["comments"]) &&
    value["comments"].every(isComment)
  );
}

export function isMention(value: unknown): value is Mention {
  return (
    isRecord(value) &&
    isString(value["id"]) &&
    isString(value["case_id"]) &&
    isString(value["case_title"]) &&
    isString(value["entity_key"]) &&
    isString(value["thread_id"]) &&
    isString(value["comment_id"]) &&
    orNull(value["author_name"]) &&
    isString(value["excerpt"]) &&
    isString(value["created_at"]) &&
    orNull(value["read_at"])
  );
}

function thread(body: unknown, status = 200): CommentThread {
  if (!isThread(body)) throw new UnexpectedResponseError(status);
  return body;
}

function unread(body: unknown): number {
  if (!isRecord(body) || !isCount(body["unread"])) throw new UnexpectedResponseError(200);
  return body["unread"];
}

const casePath = (caseId: string) => `/cases/${encodeURIComponent(caseId)}`;

/** GET /cases/{id}/comments?entity_key=… */
export async function listThreads(
  caseId: string,
  entityKey: string,
  options: CallOptions = {},
): Promise<ThreadList> {
  const query = new URLSearchParams({ entity_key: entityKey });
  const body = await apiRequest(`${casePath(caseId)}/comments?${query.toString()}`, options);
  if (
    !isRecord(body) ||
    !Array.isArray(body["threads"]) ||
    !body["threads"].every(isThread) ||
    !Array.isArray(body["members"]) ||
    !body["members"].every(isMember) ||
    typeof body["can_comment"] !== "boolean" ||
    typeof body["can_moderate"] !== "boolean"
  ) {
    throw new UnexpectedResponseError(200);
  }
  return body as unknown as ThreadList;
}

export interface CommentInput {
  body: string;
  mentions: string[];
}

/** POST /cases/{id}/comments: a new thread, or a reply when `threadId` is given. */
export async function postComment(
  caseId: string,
  entityKey: string,
  input: CommentInput,
  threadId: string | null = null,
  options: CallOptions = {},
): Promise<CommentThread> {
  const body = await apiRequest(`${casePath(caseId)}/comments`, {
    ...options,
    method: "POST",
    body: {
      entity_key: entityKey,
      ...input,
      ...(threadId === null ? {} : { thread_id: threadId }),
    },
  });
  return thread(body, 201);
}

/** PATCH /cases/{id}/comments/{comment}: your own comment. */
export async function editComment(
  caseId: string,
  commentId: string,
  input: CommentInput,
  options: CallOptions = {},
): Promise<CommentThread> {
  return thread(
    await apiRequest(`${casePath(caseId)}/comments/${encodeURIComponent(commentId)}`, {
      ...options,
      method: "PATCH",
      body: input,
    }),
  );
}

/** DELETE /cases/{id}/comments/{comment}. */
export async function deleteComment(
  caseId: string,
  commentId: string,
  options: CallOptions = {},
): Promise<void> {
  await apiRequest(`${casePath(caseId)}/comments/${encodeURIComponent(commentId)}`, {
    ...options,
    method: "DELETE",
  });
}

/** POST /cases/{id}/comment-threads/{thread}/resolve or /reopen. */
export async function setThreadResolved(
  caseId: string,
  threadId: string,
  resolved: boolean,
  options: CallOptions = {},
): Promise<CommentThread> {
  const path = `${casePath(caseId)}/comment-threads/${encodeURIComponent(threadId)}/${
    resolved ? "resolve" : "reopen"
  }`;
  return thread(await apiRequest(path, { ...options, method: "POST" }));
}

/** GET /mentions: your newest mentions. */
export async function listMentions(options: CallOptions = {}): Promise<MentionList> {
  const body = await apiRequest("/mentions", options);
  if (!isRecord(body) || !Array.isArray(body["items"]) || !body["items"].every(isMention)) {
    throw new UnexpectedResponseError(200);
  }
  return { items: body["items"], unread: unread(body) };
}

/** GET /mentions/count: how many are unread. */
export async function countUnreadMentions(options: CallOptions = {}): Promise<number> {
  return unread(await apiRequest("/mentions/count", options));
}

/** POST /mentions/read: some mentions, or all. Returns how many are still unread. */
export async function markMentionsRead(
  ids: string[] | "all",
  options: CallOptions = {},
): Promise<number> {
  return unread(
    await apiRequest("/mentions/read", {
      ...options,
      method: "POST",
      body: ids === "all" ? { all: true } : { ids },
    }),
  );
}
