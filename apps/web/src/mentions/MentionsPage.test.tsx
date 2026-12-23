/** The mentions inbox and the unread count on the user menu. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import type { Mention } from "../api/comments";
import { EMPTY_PAGE } from "../test/caseFixtures";
import { clearCookies, FakeApi, json, READY_BODY, TEST_USER } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";
import { graphLinkFor, NO_MENTIONS } from "./mentionsText";

let api: FakeApi;
let items: Mention[];

function mention(overrides: Partial<Mention> = {}): Mention {
  return {
    id: "m-1",
    case_id: "case-1",
    case_title: "Phishing wave",
    entity_key: "domain:example.org",
    thread_id: "t-1",
    comment_id: "c-1",
    author_name: "Bea Builder",
    excerpt: "@Ada Analyst can you check the registrar?",
    created_at: "2026-12-22T10:00:00Z",
    read_at: null,
    ...overrides,
  };
}

const unread = () => items.filter((item) => item.read_at === null).length;

beforeEach(() => {
  items = [
    mention(),
    mention({ id: "m-2", case_title: "Old case", read_at: "2026-12-21T10:00:00Z" }),
  ];
  api = new FakeApi()
    .on("GET", "/ready", () => json(READY_BODY))
    .on("GET", "/auth/me", () => json(TEST_USER))
    .on("GET", "/cases?limit=25", () => json(EMPTY_PAGE))
    .on("GET", "/mentions", () => json({ items, unread: unread() }))
    .on("GET", "/mentions/count", () => json({ unread: unread() }))
    .on("POST", "/mentions/read", (init) => {
      const body = JSON.parse(init.body as string) as { ids?: string[]; all?: boolean };
      items = items.map((item) =>
        body.all === true || body.ids?.includes(item.id)
          ? { ...item, read_at: "2026-12-23T10:00:00Z" }
          : item,
      );
      return json({ unread: unread() });
    })
    .install();
});

afterEach(() => {
  clearCookies();
});

describe("mentions", () => {
  it("shows the unread count on the user menu and opens the inbox", async () => {
    renderApp("/cases");
    const trigger = await screen.findByRole("button", { name: /Ada Analyst.*1 unread mention/ });
    await userEvent.click(trigger);
    const item = screen.getByRole("menuitem", { name: /Mentions/ });
    expect(within(item).getByLabelText("1 unread mention")).toHaveTextContent("1");
    await userEvent.click(item);
    expect(await screen.findByRole("heading", { name: "Mentions", level: 1 })).toBeVisible();
    await waitFor(() => {
      expect(document.title).toMatch(/^Mentions/);
    });
  });

  it("lists mentions with links to the entity and marks them read", async () => {
    renderApp("/mentions");
    const list = await screen.findByRole("list", { name: "Mentions" });
    const [first, second] = within(list).getAllByRole("listitem");
    expect(first).toHaveTextContent("Bea Builder mentioned you in Phishing wave");
    expect(first).toHaveTextContent("(unread)");
    expect(first).toHaveTextContent("can you check the registrar?");
    expect(within(first!).getByRole("link", { name: "Open in graph" })).toHaveAttribute(
      "href",
      graphLinkFor("case-1", "domain:example.org"),
    );
    expect(graphLinkFor("case-1", "domain:example.org")).toBe(
      "/cases/case-1/graph?entity=domain%3Aexample.org",
    );
    expect(second).not.toHaveTextContent("(unread)");

    await userEvent.click(within(first!).getByRole("button", { name: "Mark read" }));
    await waitFor(() => {
      expect(first).not.toHaveTextContent("(unread)");
    });
    expect(JSON.parse(api.callsTo("POST", "/mentions/read")[0]?.init.body as string)).toEqual({
      ids: ["m-1"],
    });
    expect(screen.queryByRole("button", { name: "Mark all read" })).toBeNull();
    // The menu's count catches up.
    await waitFor(() => {
      expect(screen.queryByText(/unread mention/)).toBeNull();
    });
  });

  it("marks every mention read", async () => {
    items = [mention(), mention({ id: "m-3" })];
    renderApp("/mentions");
    await userEvent.click(await screen.findByRole("button", { name: "Mark all read" }));
    await waitFor(() => {
      expect(screen.queryByText("(unread)")).toBeNull();
    });
    expect(JSON.parse(api.callsTo("POST", "/mentions/read")[0]?.init.body as string)).toEqual({
      all: true,
    });
  });

  it("says when there are none", async () => {
    items = [];
    renderApp("/mentions");
    expect(await screen.findByText(NO_MENTIONS)).toBeVisible();
  });
});
