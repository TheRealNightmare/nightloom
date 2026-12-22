import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import type { Pattern } from "../api/patterns";
import { ADMIN_USER, DNS_SHUTTLE, makeShuttle, VIEWER_USER } from "../test/caseFixtures";
import { clearCookies, FakeApi, json, noContent, READY_BODY, TEST_USER } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";
import { FOUND_STEP_HINT } from "./PatternsPage";

function makePattern(overrides: Partial<Pattern> = {}): Pattern {
  return {
    id: "domain-to-infrastructure",
    name: "Domain to infrastructure",
    description: "DNS, then the addresses.",
    steps: [
      { shuttles: ["dns"], on: "start", types: [] },
      { shuttles: ["internetdb"], on: "previous", types: ["ip_address"] },
    ],
    built_in: true,
    shared: true,
    owner_id: null,
    owner_name: null,
    mine: false,
    input_types: ["domain"],
    missing_shuttles: [],
    updated_at: null,
    ...overrides,
  };
}

const MINE = makePattern({
  id: "1d2c3b4a-0000-4000-8000-000000000001",
  name: "My recon",
  built_in: false,
  shared: false,
  owner_id: TEST_USER.id,
  owner_name: TEST_USER.display_name,
  mine: true,
  missing_shuttles: ["internetdb"],
});
const THEIRS = makePattern({
  id: "1d2c3b4a-0000-4000-8000-000000000002",
  name: "Team recon",
  built_in: false,
  shared: true,
  owner_id: "someone",
  owner_name: "Bea Builder",
});
const SHUTTLES = [
  DNS_SHUTTLE,
  makeShuttle({ name: "internetdb", title: "InternetDB", input_types: ["ip_address"] }),
  makeShuttle({ name: "port-check", title: "Port check", mode: "active" }),
  makeShuttle({ name: "site-files", title: "Site files", mode: "visit" }),
  makeShuttle({ name: "hibp-account", title: "Breached account", sensitivity: "person" }),
];

let api: FakeApi;
let patterns: Pattern[];

function serve(user = TEST_USER) {
  patterns = [makePattern(), MINE, THEIRS];
  api = new FakeApi()
    .on("GET", "/ready", () => json(READY_BODY))
    .on("GET", "/auth/me", () => json(user))
    .on("GET", "/patterns", () => json(patterns))
    .on("GET", "/shuttles", () => json(SHUTTLES))
    .install();
  document.cookie = "nightloom_csrf=csrf-token";
}

beforeEach(() => {
  serve();
});

afterEach(() => {
  clearCookies();
});

async function openPage() {
  renderApp("/patterns");
  return screen.findByRole("table", { name: "Patterns" });
}

const sent = (method: string, path: string) =>
  JSON.parse(api.callsTo(method, path).at(-1)?.init.body as string) as unknown;

describe("patterns page", () => {
  it("lists built-in, own and shared patterns with what each may do", async () => {
    const table = await openPage();
    await waitFor(() => {
      expect(document.title).toMatch(/^Patterns/);
    });
    const [builtIn, mine, theirs] = within(table).getAllByRole("row").slice(1);
    expect(builtIn).toHaveTextContent("Domain to infrastructure · built in");
    expect(builtIn).toHaveTextContent("internetdb on what step 1 found (IP addresses)");
    expect(within(builtIn!).queryByRole("button", { name: /Edit|Delete/ })).toBeNull();
    expect(within(builtIn!).getByRole("button", { name: /Save a copy/ })).toBeVisible();
    expect(mine).toHaveTextContent("My recon · yours · only you");
    expect(mine).toHaveTextContent("internetdb (not installed)");
    expect(within(mine!).getByRole("button", { name: "Edit My recon" })).toBeVisible();
    expect(within(mine!).getByRole("button", { name: "Delete My recon" })).toBeVisible();
    expect(theirs).toHaveTextContent("Team recon · shared by Bea Builder");
    expect(within(theirs!).queryByRole("button", { name: /Edit|Delete/ })).toBeNull();
  });

  it("saves a new pattern with its steps", async () => {
    api.on("POST", "/patterns", (init) => {
      const body = JSON.parse(init.body as string) as { name: string };
      const created = makePattern({ id: "new", name: body.name, built_in: false, mine: true });
      patterns = [...patterns, created];
      return json(created, 201);
    });
    await openPage();
    await userEvent.click(screen.getByRole("button", { name: "New pattern" }));
    const dialog = screen.getByRole("dialog", { name: "New pattern" });
    await userEvent.type(within(dialog).getByRole("textbox", { name: "Name" }), "Mail first");
    const first = within(dialog).getByRole("group", { name: "Step 1 Shuttles" });
    // Never active Shuttles; on the starting entities, visits and people are fine.
    expect(within(first).queryByRole("checkbox", { name: /Port check/ })).toBeNull();
    expect(within(first).getByRole("checkbox", { name: /Site files/ })).toBeVisible();
    expect(within(first).getByRole("checkbox", { name: /Breached account/ })).toBeVisible();
    await userEvent.click(within(first).getByRole("checkbox", { name: /DNS/ }));

    await userEvent.click(within(dialog).getByRole("button", { name: "Add a step" }));
    expect(within(dialog).getByRole("combobox", { name: "Runs on" })).toHaveValue("previous");
    expect(within(dialog).getByText(FOUND_STEP_HINT)).toBeVisible();
    const second = within(dialog).getByRole("group", { name: "Step 2 Shuttles" });
    // On found entities: passive Shuttles that don't look for people only.
    expect(within(second).queryByRole("checkbox", { name: /Site files/ })).toBeNull();
    expect(within(second).queryByRole("checkbox", { name: /Breached account/ })).toBeNull();
    // A step without Shuttles is not saved.
    await userEvent.click(within(dialog).getByRole("button", { name: "Save pattern" }));
    expect(within(dialog).getByRole("alert")).toHaveTextContent(
      "Choose at least one Shuttle for step 2.",
    );
    await userEvent.click(within(second).getByRole("checkbox", { name: /InternetDB/ }));
    await userEvent.selectOptions(
      within(dialog).getByRole("combobox", { name: "Runs on" }),
      "found",
    );
    await userEvent.click(within(dialog).getByRole("checkbox", { name: /Share with everyone/ }));
    await userEvent.click(within(dialog).getByRole("button", { name: "Save pattern" }));

    expect(await screen.findByRole("status")).toHaveTextContent("Saved “Mail first”.");
    expect(sent("POST", "/patterns")).toEqual({
      name: "Mail first",
      description: "",
      steps: [
        { shuttles: ["dns"], on: "start", types: [] },
        { shuttles: ["internetdb"], on: "found", types: [] },
      ],
      shared: true,
    });
  });

  it("copies a built-in pattern and shows the server's reason for a refusal", async () => {
    api.on("POST", "/patterns", () =>
      json({ detail: "You already have a pattern with this name." }, 409),
    );
    await openPage();
    await userEvent.click(
      screen.getByRole("button", { name: "Save a copy of Domain to infrastructure" }),
    );
    const dialog = screen.getByRole("dialog", { name: "New pattern" });
    expect(within(dialog).getByRole("textbox", { name: "Name" })).toHaveValue(
      "Copy of Domain to infrastructure",
    );
    await userEvent.click(within(dialog).getByRole("button", { name: "Save pattern" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "You already have a pattern with this name.",
    );
  });

  it("edits and deletes your own pattern", async () => {
    api.on("PATCH", `/patterns/${MINE.id}`, () => json({ ...MINE, name: "Renamed" }));
    api.on("DELETE", `/patterns/${MINE.id}`, () => noContent());
    await openPage();
    await userEvent.click(screen.getByRole("button", { name: "Edit My recon" }));
    const dialog = screen.getByRole("dialog", { name: "Edit My recon" });
    const name = within(dialog).getByRole("textbox", { name: "Name" });
    await userEvent.clear(name);
    await userEvent.type(name, "Renamed");
    await userEvent.click(within(dialog).getByRole("button", { name: "Save pattern" }));
    expect(await screen.findByRole("status")).toHaveTextContent("Saved “Renamed”.");
    expect(sent("PATCH", `/patterns/${MINE.id}`)).toMatchObject({ name: "Renamed", shared: false });

    await userEvent.click(screen.getByRole("button", { name: "Delete My recon" }));
    await userEvent.click(
      within(screen.getByRole("dialog", { name: "Delete “My recon”?" })).getByRole("button", {
        name: "Delete",
      }),
    );
    expect(await screen.findByText("Deleted “My recon”.")).toBeVisible();
  });

  it("lets admins delete a shared pattern, but not edit it", async () => {
    serve(ADMIN_USER);
    const table = await openPage();
    const theirs = within(table).getAllByRole("row")[3]!;
    expect(within(theirs).getByRole("button", { name: "Delete Team recon" })).toBeVisible();
    expect(within(theirs).queryByRole("button", { name: "Edit Team recon" })).toBeNull();
  });

  it("offers viewers nothing to save", async () => {
    serve(VIEWER_USER);
    await openPage();
    expect(screen.queryByRole("button", { name: "New pattern" })).toBeNull();
    expect(screen.queryByRole("button", { name: /Save a copy/ })).toBeNull();
  });
});
