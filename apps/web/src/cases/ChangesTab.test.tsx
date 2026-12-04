/** The Changes tab: the change log as sentences, filtered through the address. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import type { Change, ChangePage } from "../api/changes";
import { CASE_ID, makeChange, makeMember, serveCase } from "../test/caseFixtures";
import { clearCookies, FakeApi, json, TEST_USER } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";

let api: FakeApi;
const path = `/cases/${CASE_ID}`;
const COUNTS = { entity_added: 2, relationship_added: 1, property_changed: 1 };

function page(items: Change[], next: string | null = null, counts = COUNTS): ChangePage {
  return { items, next_cursor: next, counts };
}

const CHANGES = [
  makeChange({
    id: 4,
    kind: "property_changed",
    observed_at: "2026-11-30T10:00:00Z",
    property: "registrar",
    old_value: "Old Registrar",
    new_value: "New Registrar",
    source: "shuttle:rdap@1.0.0",
  }),
  makeChange({
    id: 3,
    kind: "relationship_added",
    observed_at: "2026-11-30T09:00:00Z",
    relationship_type: "RESOLVES_TO",
    target_key: "ip_address:192.0.2.1",
    target_type: "ip_address",
  }),
  makeChange({
    id: 2,
    entity_key: "ip_address:192.0.2.1",
    entity_type: "ip_address",
    observed_at: "2026-11-30T09:00:00Z",
  }),
  makeChange({
    id: 1,
    observed_at: "2026-11-29T15:00:00Z",
    source: "manual",
    actor_id: TEST_USER.id,
  }),
];

beforeEach(() => {
  api = new FakeApi().install();
  document.cookie = "nightloom_csrf=csrf-token";
});

afterEach(() => {
  clearCookies();
});

async function openChanges(query = "") {
  const view = renderApp(`${path}/changes${query}`);
  await screen.findByRole("heading", { name: "Changes", level: 2 });
  return view;
}

describe("changes tab", () => {
  it("is a tab for every member and lists changes by day, in words", async () => {
    serveCase(api, { role: "viewer", members: [makeMember(TEST_USER, "viewer")] });
    api.on("GET", `${path}/changes?limit=50`, () => json(page(CHANGES)));
    await openChanges();
    expect(screen.getByRole("link", { name: "Changes" })).toBeVisible();
    expect(
      await screen.findByText("2 entities added · 1 relationship added · 1 property changed"),
    ).toBeVisible();
    const today = within(screen.getByRole("region", { name: "30 November 2026" }));
    const items = today.getAllByRole("listitem");
    expect(items.map((item) => item.querySelector(".activity__text")?.textContent)).toEqual([
      "registrar changed example.org from Old Registrar to New Registrar",
      "Linked example.org resolves to 192.0.2.1",
      "Added 192.0.2.1 IP address",
    ]);
    expect(within(items[0]!).getByText("rdap")).toBeVisible();
    const yesterday = within(screen.getByRole("region", { name: "29 November 2026" }));
    // A change made by hand names the member who made it.
    expect(yesterday.getByText("Ada Analyst")).toBeVisible();
    expect(yesterday.getByRole("link", { name: "Show in graph" })).toHaveAttribute(
      "href",
      `${path}/graph?entity=domain%3Aexample.org`,
    );
  });

  it("asks the API for a window between dates and for chosen kinds", async () => {
    const user = userEvent.setup();
    serveCase(api);
    api
      .on("GET", `${path}/changes?limit=50`, () => json(page(CHANGES)))
      .on(
        "GET",
        `${path}/changes?since=2026-11-20T00%3A00%3A00.000Z&until=2026-11-23T00%3A00%3A00.000Z&limit=50`,
        () => json(page([CHANGES[0]!], null, { ...COUNTS, entity_added: 0 })),
      )
      .on(
        "GET",
        `${path}/changes?since=2026-11-20T00%3A00%3A00.000Z&until=2026-11-23T00%3A00%3A00.000Z&kind=relationship_added&kind=property_changed&limit=50`,
        () => json(page([], null, { entity_added: 0, relationship_added: 0, property_changed: 0 })),
      );
    const { router } = await openChanges("?range=custom&from=2026-11-20&to=2026-11-22");
    expect(await screen.findByText(/registrar changed/)).toBeVisible();
    expect(screen.getByLabelText("From")).toHaveValue("2026-11-20");
    await user.click(screen.getByRole("checkbox", { name: "Entities added" }));
    expect(await screen.findByText(/Nothing changed in this window/)).toBeVisible();
    expect(router.state.location.search).toContain("kind=relationship_added");
    // Back to all time: the dates go.
    await user.selectOptions(screen.getByLabelText("When"), "all");
    await waitFor(() => {
      expect(router.state.location.search).not.toContain("from=");
    });
  });

  it("narrows to one entity and back", async () => {
    const user = userEvent.setup();
    serveCase(api);
    api
      .on("GET", `${path}/changes?limit=50`, () => json(page(CHANGES)))
      .on("GET", `${path}/changes?entity=ip_address%3A192.0.2.1&limit=50`, () =>
        json(page(CHANGES.slice(1, 3))),
      );
    await openChanges();
    const subject = (await screen.findAllByRole("button", { name: "192.0.2.1" }))[0]!;
    await user.click(subject);
    expect(await screen.findByText(/and its relationships/)).toHaveTextContent(
      "Only 192.0.2.1 and its relationships.",
    );
    await waitFor(() => {
      expect(screen.queryByText(/registrar changed/)).not.toBeInTheDocument();
    });
    await user.click(screen.getByRole("button", { name: "Show every entity" }));
    expect(await screen.findByText(/registrar changed/)).toBeVisible();
  });

  it("loads older changes page by page", async () => {
    const user = userEvent.setup();
    serveCase(api);
    api
      .on("GET", `${path}/changes?limit=50`, () => json(page(CHANGES.slice(0, 2), "next-page")))
      .on("GET", `${path}/changes?limit=50&cursor=next-page`, () => json(page(CHANGES.slice(2))));
    await openChanges();
    await screen.findByText(/registrar changed/);
    await user.click(screen.getByRole("button", { name: "Load more" }));
    expect(await screen.findByText("29 November 2026")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Load more" })).not.toBeInTheDocument();
  });

  it("explains an empty history, and a failed load", async () => {
    serveCase(api);
    api.on("GET", `${path}/changes?limit=50`, () =>
      json(page([], null, { entity_added: 0, relationship_added: 0, property_changed: 0 })),
    );
    const view = await openChanges();
    expect(await screen.findByText(/Changes are recorded from version 0.5.0 on/)).toBeVisible();
    view.unmount();
    api.on("GET", `${path}/changes?limit=50`, () => json({ detail: "Broken" }, 500));
    await openChanges();
    expect(await screen.findByRole("button", { name: "Try again" })).toBeVisible();
  });
});
