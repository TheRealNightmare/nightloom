/** /admin/opencti: connecting OpenCTI servers, testing them, new tokens, TLS and removing. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import type { OpenctiServer } from "../api/opencti";
import { NOT_READY } from "../cases/openctiText";
import { ADMIN_USER, makeOpenctiServer } from "../test/caseFixtures";
import { clearCookies, FakeApi, json, noContent, READY_BODY } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";

let api: FakeApi;
let servers: OpenctiServer[];
let ready: boolean;
const URL = "/admin/opencti-servers";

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

describe("OpenCTI page", () => {
  it("connects a server and never shows its key", async () => {
    const created = makeOpenctiServer({ test_status: "testing", version: null, tested_at: null });
    api.on("POST", URL, () => {
      servers = [{ ...created, test_status: "ok", version: "6.9.4" }];
      return json(created, 201);
    });
    renderApp("/admin/opencti");
    expect(await screen.findByText("No OpenCTI server is connected.")).toBeVisible();
    expect(document.title).toMatch(/^OpenCTI/);
    const form = screen.getByRole("form", { name: "Connect an OpenCTI server" });
    await userEvent.click(within(form).getByRole("button", { name: "Connect server" }));
    expect(screen.getByRole("alert")).toHaveTextContent(
      "Give a name, the server's address and an API token.",
    );
    await userEvent.type(within(form).getByLabelText("Name"), "Team OpenCTI");
    await userEvent.type(within(form).getByLabelText("Address"), "https://opencti.example.org");
    await userEvent.type(within(form).getByLabelText("API token"), "secret-key-1234");
    await userEvent.click(within(form).getByRole("checkbox"));
    await userEvent.click(within(form).getByRole("button", { name: "Connect server" }));
    expect(bodyOf("POST", URL)).toEqual({
      name: "Team OpenCTI",
      url: "https://opencti.example.org",
      api_key: "secret-key-1234",
      verify_tls: false,
    });
    expect(await screen.findByText("Connected Team OpenCTI. Testing it now.")).toBeVisible();
    const item = screen.getByRole("listitem", { name: "Team OpenCTI" });
    // Read again while it is tested, until the test ends.
    await waitFor(
      () => {
        expect(within(item).getByText("Connected · OpenCTI 6.9.4")).toBeVisible();
      },
      { timeout: 4000 },
    );
    expect(within(item).getByText(/token d7f…4c5d/)).toBeVisible();
    expect(screen.queryByText("secret-key-1234")).toBeNull();
    expect(within(form).getByLabelText("API token")).toHaveValue("");
  });

  it("says when keys can't be kept", async () => {
    ready = false;
    renderApp("/admin/opencti");
    expect(await screen.findByText(NOT_READY)).toBeVisible();
    expect(screen.queryByRole("form", { name: "Connect an OpenCTI server" })).toBeNull();
  });

  it("tests, rekeys, toggles TLS and removes a server", async () => {
    servers = [makeOpenctiServer({ test_status: "failed", test_error: "unauthorized" })];
    const one = `${URL}/m-1`;
    api
      .on("POST", `${one}/test`, () => json(makeOpenctiServer({ test_status: "testing" }), 202))
      .on("PATCH", one, () => json(makeOpenctiServer({ verify_tls: false })))
      .on("DELETE", one, () => noContent());
    renderApp("/admin/opencti");
    const item = await screen.findByRole("listitem", { name: "Team OpenCTI" });
    expect(within(item).getByText("Failed: the API token was refused")).toBeVisible();

    await userEvent.click(within(item).getByRole("button", { name: "Test Team OpenCTI" }));
    expect(within(item).getByText("Testing…")).toBeVisible();
    expect(api.callsTo("POST", `${one}/test`)).toHaveLength(1);

    await userEvent.click(
      within(item).getByRole("button", { name: "Stop checking the certificate of Team OpenCTI" }),
    );
    expect(bodyOf("PATCH", one)).toEqual({ verify_tls: false });
    expect(await within(item).findByText(/certificate not checked/)).toBeVisible();

    await userEvent.click(within(item).getByRole("button", { name: "New token for Team OpenCTI" }));
    const dialog = await screen.findByRole("dialog", { name: "New token for Team OpenCTI" });
    await userEvent.type(within(dialog).getByLabelText("API token"), "another-key");
    await userEvent.click(within(dialog).getByRole("button", { name: "Replace token" }));
    expect(bodyOf("PATCH", one)).toEqual({ api_key: "another-key" });

    await userEvent.click(within(item).getByRole("button", { name: "Remove Team OpenCTI" }));
    const confirm = await screen.findByRole("dialog", { name: "Remove Team OpenCTI?" });
    await userEvent.click(within(confirm).getByRole("button", { name: "Remove" }));
    expect(await screen.findByText("Removed Team OpenCTI.")).toBeVisible();
    expect(screen.queryByRole("listitem", { name: "Team OpenCTI" })).toBeNull();
  });
});
