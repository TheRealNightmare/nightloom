/**
 * The live update stream (GET /api/v1/live): one EventSource per tab, loaded
 * on demand. The browser reconnects a dropped stream by itself; hints missed
 * meanwhile are covered by a "resync" once it is back.
 */
import { API_BASE } from "../api/client";
import { MENTIONS_CHANGED_EVENT } from "../components/mentionsEvents";
import { emitLive, setPresence, type LiveHint, type LiveKind, type Present } from "./bus";

const HINTS: readonly LiveKind[] = ["graph", "comments", "mentions", "resync"];

function parse(data: unknown): Record<string, unknown> {
  if (typeof data !== "string") return {};
  try {
    const value: unknown = JSON.parse(data);
    return typeof value === "object" && value !== null && !Array.isArray(value)
      ? (value as Record<string, unknown>)
      : {};
  } catch {
    return {};
  }
}

function people(body: Record<string, unknown>): Present[] {
  const list = body["presence"];
  if (!Array.isArray(list)) return [];
  return list.flatMap((item: unknown) => {
    if (typeof item !== "object" || item === null) return [];
    const { user_id: id, display_name: name } = item as Record<string, unknown>;
    return typeof id === "string" && typeof name === "string"
      ? [{ user_id: id, display_name: name }]
      : [];
  });
}

/** Open the stream for a case (or just your own hints); returns a function that closes it. */
export function openLive(caseId: string | null): () => void {
  const query = caseId === null ? "" : `?${new URLSearchParams({ case: caseId }).toString()}`;
  const source = new EventSource(`${API_BASE}/live${query}`);
  let connected = false;

  source.addEventListener("ready", (event) => {
    if (caseId !== null) setPresence(caseId, people(parse(event.data)));
    // Back after a drop: what changed meanwhile was not heard.
    if (connected) emitLive({ kind: "resync", by: null });
    connected = true;
  });
  source.addEventListener("presence", (event) => {
    if (caseId !== null) setPresence(caseId, people(parse(event.data)));
  });
  for (const kind of HINTS) {
    source.addEventListener(kind, (event) => {
      const body = parse(event.data);
      const hint: LiveHint = { kind, by: typeof body["by"] === "string" ? body["by"] : null };
      if (typeof body["entity"] === "string") hint.entity = body["entity"];
      if (kind === "mentions" || kind === "resync") {
        window.dispatchEvent(new Event(MENTIONS_CHANGED_EVENT));
      }
      emitLive(hint);
    });
  }
  // Access ended (signed out, or removed from the case): do not reconnect.
  source.addEventListener("end", () => {
    source.close();
    if (caseId !== null) setPresence(caseId, []);
  });

  return () => {
    source.close();
    if (caseId !== null) setPresence(null, []);
  };
}
