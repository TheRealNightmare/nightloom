/**
 * Live update hints, shared by the page's components. The connection
 * (./connection.ts, loaded on demand) feeds them in; components refetch what
 * changed through the usual API calls.
 */
import { useEffect, useRef, useSyncExternalStore } from "react";

export type LiveKind = "graph" | "comments" | "mentions" | "resync";

export interface LiveHint {
  kind: LiveKind;
  /** The member whose request caused the change, if any. */
  by: string | null;
  /** For comments: the entity whose threads changed. */
  entity?: string;
}

export interface Present {
  user_id: string;
  display_name: string;
}

type Listener = (hint: LiveHint) => void;

const listeners = new Set<Listener>();
const NOBODY: readonly Present[] = [];
let presence: { caseId: string | null; people: readonly Present[] } = {
  caseId: null,
  people: NOBODY,
};
const presenceListeners = new Set<() => void>();

export function emitLive(hint: LiveHint): void {
  for (const listener of [...listeners]) listener(hint);
}

export function onLive(listener: Listener): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function setPresence(caseId: string | null, people: readonly Present[]): void {
  presence = { caseId, people };
  for (const listener of [...presenceListeners]) listener();
}

function subscribePresence(listener: () => void): () => void {
  presenceListeners.add(listener);
  return () => {
    presenceListeners.delete(listener);
  };
}

/** Who has this case open right now (yourself included). */
export function usePresence(caseId: string): readonly Present[] {
  const current = useSyncExternalStore(
    subscribePresence,
    () => presence,
    () => presence,
  );
  return current.caseId === caseId ? current.people : NOBODY;
}

/** Calls `handler` for each hint; the latest handler is used without resubscribing. */
export function useLiveHint(handler: Listener): void {
  const latest = useRef(handler);
  useEffect(() => {
    latest.current = handler;
  });
  useEffect(
    () =>
      onLive((hint) => {
        latest.current(hint);
      }),
    [],
  );
}
