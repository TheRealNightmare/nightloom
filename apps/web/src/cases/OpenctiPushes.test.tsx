/** Settings → Send to OpenCTI: choosing a server, person data with a reason, and the pushes. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import type { OpenctiPush } from "../api/opencti";
import { CASE_ID, makeOpenctiPush, serveCase } from "../test/caseFixtures";
import { clearCookies, FakeApi, json } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";
import { NO_SERVERS, PUSH_HINT } from "./openctiText";

let api: FakeApi;
const path = `/cases/${CASE_ID}`;
const url = `${path}/opencti-pushes`;
const SERVERS = [
  { id: "m-1", name: "Team OpenCTI" },
  { id: "m-2", name: "CERT OpenCTI" },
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
  return screen.findByRole("region", { name: "Send to OpenCTI" });
}

const bodyOf = (method: string, route: string) =>
  JSON.parse(api.callsTo(method, route).at(-1)?.init.body as string) as unknown;

describe("send to OpenCTI", () => {
  it("says when no server is connected", async () => {
    const section = await openSettings();
    expect(within(section).getByText(PUSH_HINT)).toBeVisible();
    expect(await within(section).findByText(NO_SERVERS)).toBeVisible();
    expect(within(section).queryByRole("button", { name: "Push to OpenCTI" })).toBeNull();
  });

  it("pushes redacted, then shows how the push ended", async () => {
    let items: OpenctiPush[] = [];
    const queued = makeOpenctiPush({
      server_id: "m-2",
      server_name: "CERT OpenCTI",
      status: "queued",
      file_id: null,
      objects: null,
      link: null,
      finished_at: null,
    });
    api.on("POST", url, () => {
      items = [
        {
          ...queued,
          status: "done",
          objects: 12,
          link: "https://opencti.example.org/dashboard/data/import",
        },
      ];
      return json(queued, 202);
    });
    serveCase(api, { openctiServers: SERVERS });
    api.on("GET", url, () => json({ items, servers: SERVERS }));
    renderApp(`${path}/settings`);
    const section = await screen.findByRole("region", { name: "Send to OpenCTI" });
    await userEvent.selectOptions(await within(section).findByLabelText("OpenCTI server"), "m-2");
    await userEvent.click(within(section).getByRole("button", { name: "Push to OpenCTI" }));
    expect(bodyOf("POST", url)).toEqual({ server_id: "m-2", include_person_data: false });
    const list = within(section).getByRole("list", { name: "OpenCTI pushes" });
    expect(within(list).getByText("Waiting for the worker…")).toBeVisible();
    expect(within(section).getByRole("button", { name: "Push under way…" })).toBeDisabled();
    await waitFor(
      () => {
        expect(within(list).getByText("Uploaded · 12 STIX objects")).toBeVisible();
      },
      { timeout: 5000 },
    );
    expect(within(list).getByRole("link", { name: "Open OpenCTI's imports" })).toHaveAttribute(
      "href",
      "https://opencti.example.org/dashboard/data/import",
    );
  });

  it("asks for a reason to include person-related data", async () => {
    api.on("POST", url, () => json(makeOpenctiPush({ include_person_data: true }), 202));
    const section = await openSettings({ openctiServers: SERVERS });
    await within(section).findByLabelText("OpenCTI server");
    await userEvent.click(within(section).getByRole("checkbox", { name: /person-related data/ }));
    await userEvent.type(within(section).getByLabelText("Reason"), "short");
    await userEvent.click(within(section).getByRole("button", { name: "Push to OpenCTI" }));
    expect(within(section).getByRole("alert")).toHaveTextContent(/at least 10 characters/);
    expect(api.callsTo("POST", url)).toHaveLength(0);
    await userEvent.type(within(section).getByLabelText("Reason"), " but now long enough");
    await userEvent.click(within(section).getByRole("button", { name: "Push to OpenCTI" }));
    expect(bodyOf("POST", url)).toEqual({
      server_id: "m-1",
      include_person_data: true,
      reason: "short but now long enough",
    });
  });

  it("shows failed pushes in words", async () => {
    const section = await openSettings({
      openctiServers: SERVERS,
      openctiPushes: [
        makeOpenctiPush({ status: "failed", file_id: null, error: "tls", link: null }),
      ],
    });
    expect(
      await within(section).findByText("Failed: its certificate was not accepted"),
    ).toBeVisible();
  });
});
