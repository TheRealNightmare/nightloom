/** /admin/misp: connecting MISP servers, testing them, new keys, TLS and removing. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import type { MispServer } from "../api/misp";
import { NOT_READY } from "../cases/mispText";
import { ADMIN_USER, makeMispServer } from "../test/caseFixtures";
import { clearCookies, FakeApi, json, noContent, READY_BODY } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";

let api: FakeApi;
let servers: MispServer[];
let ready: boolean;
const URL = "/admin/misp-servers";

beforeEach(() => {
  servers = [];
  ready = true;
  api = new FakeApi()
    .on("GET", "/ready", () => json(READY_BODY))
    .on("GET", "/auth/me", () => json(ADMIN_USER))
    .on("GET", URL, () => json({ items: servers, ready }))
    .install();
  document.cookie = "nightloom_csrf=csrf-token";
});

afterEach(() => {
  clearCookies();
});

const bodyOf = (method: string, route: string) =>
  JSON.parse(api.callsTo(method, route).at(-1)?.init.body as string) as unknown;

describe("MISP page", () => {
  it("connects a server and never shows its key", async () => {
    const created = makeMispServer({ test_status: "testing", version: null, tested_at: null });
    api.on("POST", URL, () => {
      servers = [{ ...created, test_status: "ok", version: "2.5.2" }];
      return json(created, 201);
    });
    renderApp("/admin/misp");
    expect(await screen.findByText("No MISP server is connected.")).toBeVisible();
    expect(document.title).toMatch(/^MISP/);
    const form = screen.getByRole("form", { name: "Connect a MISP server" });
    await userEvent.click(within(form).getByRole("button", { name: "Connect server" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Give a name, the server's address and an API key.",
    );
    await userEvent.type(within(form).getByLabelText("Name"), "Team MISP");
    await userEvent.type(within(form).getByLabelText("Address"), "https://misp.example.org");
    await userEvent.type(within(form).getByLabelText("API key"), "secret-key-1234");
    await userEvent.click(within(form).getByRole("checkbox"));
    await userEvent.click(within(form).getByRole("button", { name: "Connect server" }));
    expect(bodyOf("POST", URL)).toEqual({
      name: "Team MISP",
      url: "https://misp.example.org",
      api_key: "secret-key-1234",
      verify_tls: false,
    });
    expect(await screen.findByText("Connected Team MISP. Testing it now.")).toBeVisible();
    const item = screen.getByRole("listitem", { name: "Team MISP" });
    // Read again while it is tested, until the test ends.
    await waitFor(
      () => {
        expect(within(item).getByText("Connected · MISP 2.5.2")).toBeVisible();
      },
      { timeout: 4000 },
    );
    expect(within(item).getByText(/key Misp…pqrs/)).toBeVisible();
    expect(screen.queryByText("secret-key-1234")).toBeNull();
    expect(within(form).getByLabelText("API key")).toHaveValue("");
  });

  it("says when keys can't be kept", async () => {
    ready = false;
    renderApp("/admin/misp");
    expect(await screen.findByText(NOT_READY)).toBeVisible();
    expect(screen.queryByRole("form", { name: "Connect a MISP server" })).toBeNull();
  });

  it("tests, rekeys, toggles TLS and removes a server", async () => {
    servers = [makeMispServer({ test_status: "failed", test_error: "http_401" })];
    const one = `${URL}/m-1`;
    api
      .on("POST", `${one}/test`, () => json(makeMispServer({ test_status: "testing" }), 202))
      .on("PATCH", one, () => json(makeMispServer({ verify_tls: false })))
      .on("DELETE", one, () => noContent());
    renderApp("/admin/misp");
    const item = await screen.findByRole("listitem", { name: "Team MISP" });
    expect(within(item).getByText("Failed: the API key was refused")).toBeVisible();

    await userEvent.click(within(item).getByRole("button", { name: "Test Team MISP" }));
    expect(within(item).getByText("Testing…")).toBeVisible();
    expect(api.callsTo("POST", `${one}/test`)).toHaveLength(1);

    await userEvent.click(
      within(item).getByRole("button", { name: "Stop checking the certificate of Team MISP" }),
    );
    expect(bodyOf("PATCH", one)).toEqual({ verify_tls: false });
    expect(await within(item).findByText(/certificate not checked/)).toBeVisible();

    await userEvent.click(within(item).getByRole("button", { name: "New key for Team MISP" }));
    const dialog = await screen.findByRole("dialog", { name: "New key for Team MISP" });
    await userEvent.type(within(dialog).getByLabelText("API key"), "another-key");
    await userEvent.click(within(dialog).getByRole("button", { name: "Replace key" }));
    expect(bodyOf("PATCH", one)).toEqual({ api_key: "another-key" });

    await userEvent.click(within(item).getByRole("button", { name: "Remove Team MISP" }));
    const confirm = await screen.findByRole("dialog", { name: "Remove Team MISP?" });
    await userEvent.click(within(confirm).getByRole("button", { name: "Remove" }));
    expect(await screen.findByText("Removed Team MISP.")).toBeVisible();
    expect(screen.queryByRole("listitem", { name: "Team MISP" })).toBeNull();
  });
});
