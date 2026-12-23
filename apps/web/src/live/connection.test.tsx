import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { AuthContext, type AuthContextValue } from "../auth/context";
import { Presence } from "../cases/Presence";
import { MENTIONS_CHANGED_EVENT } from "../components/mentionsEvents";
import { EMPTY_PAGE } from "../test/caseFixtures";
import { clearCookies, FakeApi, json, READY_BODY, TEST_USER } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";
import { onLive, setPresence, type LiveHint } from "./bus";
import { openLive } from "./connection";

class FakeEventSource {
  static made: FakeEventSource[] = [];
  readonly listeners = new Map<string, ((event: MessageEvent) => void)[]>();
  closed = false;

  readonly url: string;

  constructor(url: string) {
    this.url = url;
    FakeEventSource.made.push(this);
  }

  addEventListener(type: string, listener: (event: MessageEvent) => void) {
    this.listeners.set(type, [...(this.listeners.get(type) ?? []), listener]);
  }

  close() {
    this.closed = true;
  }

  fire(type: string, data: unknown) {
    const event = new MessageEvent(type, { data: JSON.stringify(data) });
    for (const listener of this.listeners.get(type) ?? []) listener(event);
  }
}

const BEA = { user_id: "u-bea", display_name: "Bea Builder" };
const ME = { user_id: TEST_USER.id, display_name: TEST_USER.display_name };

beforeEach(() => {
  FakeEventSource.made = [];
  vi.stubGlobal("EventSource", FakeEventSource);
});

afterEach(() => {
  vi.unstubAllGlobals();
  setPresence(null, []);
  clearCookies();
});

function latest(): FakeEventSource {
  const source = FakeEventSource.made.at(-1);
  if (!source) throw new Error("no stream opened");
  return source;
}

const auth: AuthContextValue = {
  state: { status: "signed_in", user: TEST_USER },
  login: vi.fn(),
  logout: vi.fn(),
  changePassword: vi.fn(),
};

describe("the live stream", () => {
  it("passes hints on and keeps presence", () => {
    const hints: LiveHint[] = [];
    const stop = onLive((hint) => hints.push(hint));
    const mentioned = vi.fn();
    window.addEventListener(MENTIONS_CHANGED_EVENT, mentioned);
    const close = openLive("case-1");
    const source = latest();
    expect(source.url).toBe("/api/v1/live?case=case-1");

    render(
      <AuthContext.Provider value={auth}>
        <Presence caseId="case-1" />
      </AuthContext.Provider>,
    );
    act(() => {
      source.fire("ready", { presence: [ME] });
    });
    // Only yourself: nothing to show.
    expect(screen.queryByRole("status")).toBeNull();
    act(() => {
      source.fire("presence", { presence: [BEA, ME, { user_id: 7 }] });
    });
    expect(screen.getByRole("status", { name: "Also here: Bea Builder" })).toHaveTextContent("B");

    source.fire("graph", { by: "u-bea" });
    source.fire("comments", { by: null, entity: "domain:example.org" });
    source.fire("mentions", {});
    source.fire("graph", "not an object");
    expect(hints).toEqual([
      { kind: "graph", by: "u-bea" },
      { kind: "comments", by: null, entity: "domain:example.org" },
      { kind: "mentions", by: null },
      { kind: "graph", by: null },
    ]);
    expect(mentioned).toHaveBeenCalledTimes(1);

    // Back after a drop: everything is reloaded once.
    source.fire("ready", { presence: [ME] });
    expect(hints.at(-1)).toEqual({ kind: "resync", by: null });

    act(() => {
      source.fire("end", {});
    });
    expect(source.closed).toBe(true);
    expect(screen.queryByRole("status")).toBeNull();
    close();
    stop();
    window.removeEventListener(MENTIONS_CHANGED_EVENT, mentioned);
  });

  it("follows the page: the case's stream in a case, your own elsewhere", async () => {
    new FakeApi()
      .on("GET", "/ready", () => json(READY_BODY))
      .on("GET", "/auth/me", () => json(TEST_USER))
      .on("GET", "/cases?limit=25", () => json(EMPTY_PAGE))
      .install();
    renderApp("/cases");
    await waitFor(() => {
      expect(FakeEventSource.made.map((source) => source.url)).toEqual(["/api/v1/live"]);
    });
  });
});
