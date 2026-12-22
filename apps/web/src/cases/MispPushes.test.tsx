/** Settings → Send to MISP: choosing a server, person data with a reason, and the pushes. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import type { MispPush } from "../api/misp";
import { CASE_ID, makeMispPush, serveCase } from "../test/caseFixtures";
import { clearCookies, FakeApi, json } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";
import { NO_SERVERS, PUSH_HINT } from "./mispText";

let api: FakeApi;
const path = `/cases/${CASE_ID}`;
const url = `${path}/misp-pushes`;
const SERVERS = [
  { id: "m-1", name: "Team MISP" },
  { id: "m-2", name: "CERT MISP" },
];

beforeEach(() => {
  api = new FakeApi().install();
  document.cookie = "nightloom_csrf=csrf-token";
});

afterEach(() => {
  clearCookies();
});

type ServeOptions = Parameters<typeof serveCase>[1];

async function openSettings(options: ServeOptions = {}) {
  serveCase(api, options);
  renderApp(`${path}/settings`);
  return screen.findByRole("region", { name: "Send to MISP" });
}

const bodyOf = (method: string, route: string) =>
  JSON.parse(api.callsTo(method, route).at(-1)?.init.body as string) as unknown;

describe("send to MISP", () => {
  it("says when no server is connected", async () => {
    const section = await openSettings();
    expect(within(section).getByText(PUSH_HINT)).toBeVisible();
    expect(await within(section).findByText(NO_SERVERS)).toBeVisible();
    expect(within(section).queryByRole("button", { name: "Push to MISP" })).toBeNull();
  });

  it("pushes redacted, then shows how the push ended", async () => {
    let items: MispPush[] = [];
    const queued = makeMispPush({
      server_id: "m-2",
      server_name: "CERT MISP",
      status: "queued",
      action: null,
      attributes: null,
      link: null,
      finished_at: null,
    });
    api.on("POST", url, () => {
      items = [
        {
          ...queued,
          status: "done",
          action: "added",
          attributes: 12,
          link: "https://misp.example.org/events/view/7",
        },
      ];
      return json(queued, 202);
    });
    serveCase(api, { mispServers: SERVERS });
    api.on("GET", url, () => json({ items, servers: SERVERS }));
    renderApp(`${path}/settings`);
    const section = await screen.findByRole("region", { name: "Send to MISP" });
    await userEvent.selectOptions(await within(section).findByLabelText("MISP server"), "m-2");
    await userEvent.click(within(section).getByRole("button", { name: "Push to MISP" }));
    expect(bodyOf("POST", url)).toEqual({ server_id: "m-2", include_person_data: false });
    const list = within(section).getByRole("list", { name: "MISP pushes" });
    expect(within(list).getByText("Waiting for the worker…")).toBeVisible();
    expect(within(section).getByRole("button", { name: "Push under way…" })).toBeDisabled();
    await waitFor(
      () => {
        expect(within(list).getByText("Added · 12 attributes")).toBeVisible();
      },
      { timeout: 5000 },
    );
    expect(within(list).getByRole("link", { name: "Open the event in MISP" })).toHaveAttribute(
      "href",
      "https://misp.example.org/events/view/7",
    );
  });

  it("asks for a reason to include person-related data", async () => {
    api.on("POST", url, () => json(makeMispPush({ include_person_data: true }), 202));
    const section = await openSettings({ mispServers: SERVERS });
    await within(section).findByLabelText("MISP server");
    await userEvent.click(within(section).getByRole("checkbox", { name: /person-related data/ }));
    await userEvent.type(within(section).getByLabelText("Reason"), "short");
    await userEvent.click(within(section).getByRole("button", { name: "Push to MISP" }));
    expect(within(section).getByRole("alert")).toHaveTextContent(/at least 10 characters/);
    expect(api.callsTo("POST", url)).toHaveLength(0);
    await userEvent.type(within(section).getByLabelText("Reason"), " but now long enough");
    await userEvent.click(within(section).getByRole("button", { name: "Push to MISP" }));
    expect(bodyOf("POST", url)).toEqual({
      server_id: "m-1",
      include_person_data: true,
      reason: "short but now long enough",
    });
  });

  it("shows failed pushes in words", async () => {
    const section = await openSettings({
      mispServers: SERVERS,
      mispPushes: [makeMispPush({ status: "failed", action: null, error: "tls", link: null })],
    });
    expect(
      await within(section).findByText("Failed: its certificate was not accepted"),
    ).toBeVisible();
  });
});
