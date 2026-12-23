import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import type { InstalledShuttle, ListedShuttle, ShuttlesOverview } from "../api/shuttleRegistry";
import { ADMIN_USER, DNS_SHUTTLE, makeShuttle } from "../test/caseFixtures";
import { clearCookies, FakeApi, json, READY_BODY } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";
import { APP_VERSION } from "../version";

let api: FakeApi;
let info: ShuttlesOverview;

const OUTSIDE: InstalledShuttle = {
  shuttle: makeShuttle({ name: "outside-lookup", title: "Outside lookup" }),
  package: "nightloom-shuttle-outside",
  package_version: "1.0.0",
  built_in: false,
  usable: false,
  approval: null,
};
const DNS: InstalledShuttle = {
  shuttle: DNS_SHUTTLE,
  package: "nightloom-shuttle-dns",
  package_version: "0.9.0",
  built_in: true,
  usable: true,
  approval: null,
};
const LISTED: ListedShuttle = {
  name: "example-lookup",
  package: "nightloom-shuttle-example",
  version: "1.2.0",
  summary: "Looks up example.org records for a domain.",
  author: "Someone",
  license: "MIT",
  homepage: "https://github.com/someone/nightloom-shuttle-example",
  mode: "passive",
  accepts: ["domain"],
  network: true,
  installed_version: null,
};
const INFO: ShuttlesOverview = {
  installed: [OUTSIDE, DNS],
  index: {
    status: "ok",
    source: "https://raw.githubusercontent.com/TheRealNightmare/nightloom/main/registry/index.json",
    error: null,
    updated_at: "2026-12-23T10:00:00Z",
    fetch_enabled: true,
    entries: [LISTED],
  },
};
const ENABLED: InstalledShuttle = {
  ...OUTSIDE,
  usable: true,
  approval: {
    version: "1.0.0",
    reason: "Read its code; it only queries example.org.",
    approved_by: "admin@example.org",
    approved_at: "2026-12-23T11:00:00Z",
  },
};

beforeEach(() => {
  info = INFO;
  api = new FakeApi()
    .on("GET", "/ready", () => json(READY_BODY))
    .on("GET", "/auth/me", () => json(ADMIN_USER))
    .on("GET", "/admin/shuttles", () => json(info))
    .install();
  document.cookie = "nightloom_csrf=csrf-token";
});

afterEach(() => {
  clearCookies();
});

async function openPage() {
  renderApp("/admin/shuttles");
  return screen.findByRole("table", { name: "Third-party Shuttles" });
}

describe("Shuttles admin page", () => {
  it("lists third-party Shuttles, the built-in ones, and the index", async () => {
    const table = await openPage();
    expect(document.title).toMatch(/^Shuttles/);
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(1);
    expect(rows[0]).toHaveTextContent("nightloom-shuttle-outside==1.0.0");
    expect(rows[0]).toHaveTextContent("Off");
    expect(screen.getByText("1 built-in Shuttles")).toBeInTheDocument();
    expect(screen.getByTestId("index-status")).toHaveTextContent(
      /^1 listed · read from the registry/,
    );
    const listed = screen.getByRole("list", { name: "Listed Shuttles" });
    expect(within(listed).getByText("Not installed")).toBeVisible();
    expect(within(listed).getByRole("link", { name: "code" })).toHaveAttribute(
      "href",
      LISTED.homepage,
    );
    expect(within(listed).getByText(/FROM ghcr.io\/therealnightmare/)).toHaveTextContent(
      `nightloom-backend:${APP_VERSION}`,
    );
    expect(within(listed).getByText(/uv pip install/)).toHaveTextContent(
      "nightloom-shuttle-example==1.2.0",
    );
  });

  it("enables a Shuttle with a reason", async () => {
    api.on("POST", "/admin/shuttles/outside-lookup/approve", () =>
      json({ ...INFO, installed: [ENABLED, DNS] }),
    );
    await openPage();
    await userEvent.click(screen.getByRole("button", { name: "Enable outside-lookup" }));
    const dialog = screen.getByRole("dialog", { name: "Enable Outside lookup?" });
    const submit = within(dialog).getByRole("button", { name: "Enable" });
    await userEvent.type(within(dialog).getByLabelText("Why do you trust it?"), "too short");
    expect(submit).toBeDisabled();
    await userEvent.type(within(dialog).getByLabelText("Why do you trust it?"), " but now long");
    await userEvent.click(submit);
    expect(await screen.findByRole("status")).toHaveTextContent("outside-lookup is enabled.");
    const [call] = api.callsTo("POST", "/admin/shuttles/outside-lookup/approve");
    expect(JSON.parse(call?.init.body as string)).toEqual({ reason: "too short but now long" });
    expect(screen.getByRole("button", { name: "Turn off outside-lookup" })).toBeVisible();
    expect(screen.getByText(/by admin@example.org/)).toBeVisible();
  });

  it("turns a Shuttle off after confirming, then reloads", async () => {
    info = { ...INFO, installed: [ENABLED, DNS] };
    api.on("DELETE", "/admin/shuttles/outside-lookup/approval", () => {
      info = INFO;
      return new Response(null, { status: 204 });
    });
    await openPage();
    await userEvent.click(screen.getByRole("button", { name: "Turn off outside-lookup" }));
    const dialog = screen.getByRole("dialog", { name: "Turn off Outside lookup?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Turn off" }));
    expect(await screen.findByRole("status")).toHaveTextContent("outside-lookup is off.");
    expect(await screen.findByRole("button", { name: "Enable outside-lookup" })).toBeVisible();
  });

  it("explains an approval for an older version", async () => {
    info = {
      ...INFO,
      installed: [{ ...ENABLED, usable: false, package_version: "1.1.0" }, DNS],
    };
    const table = await openPage();
    expect(within(table).getByText("Off: enabled for 1.0.0, now 1.1.0")).toBeVisible();
  });

  it("refreshes the index and shows a failed read", async () => {
    api.on("POST", "/admin/shuttles/index/refresh", () =>
      json(
        {
          ...INFO,
          index: { ...INFO.index, status: "failed", error: "http_404" },
        },
        202,
      ),
    );
    await openPage();
    await userEvent.click(screen.getByRole("button", { name: "Refresh" }));
    expect(await screen.findByTestId("index-status")).toHaveTextContent(
      "The last read failed: the server answered 404. The list below is from before.",
    );
  });

  it("uploads an index file", async () => {
    info = {
      ...INFO,
      index: { ...INFO.index, fetch_enabled: false, status: null, entries: [] },
    };
    api.on("PUT", "/admin/shuttles/index", () =>
      json({ ...INFO, index: { ...INFO.index, source: "uploaded", fetch_enabled: false } }),
    );
    await openPage();
    expect(screen.getByTestId("index-status")).toHaveTextContent("Not read yet.");
    expect(screen.queryByRole("button", { name: "Refresh" })).toBeNull();
    const file = new File(['{"format": 1, "shuttles": []}'], "index.json", {
      type: "application/json",
    });
    await userEvent.upload(screen.getByLabelText("Upload index.json"), file);
    expect(await screen.findByRole("status")).toHaveTextContent("Index uploaded.");
    expect(api.callsTo("PUT", "/admin/shuttles/index")).toHaveLength(1);
    expect(screen.getByTestId("index-status")).toHaveTextContent(/from an uploaded file/);
  });
});
