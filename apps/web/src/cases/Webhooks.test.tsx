/** Settings → Webhooks: adding (secret shown once), test, pause, deliveries, delete. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { CASE_ID, makeWebhook, serveCase } from "../test/caseFixtures";
import { clearCookies, FakeApi, json, noContent } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";
import { SECRET_HINT, WEBHOOKS_HINT } from "./webhookText";

let api: FakeApi;
const path = `/cases/${CASE_ID}`;
const url = `${path}/webhooks`;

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
  return screen.findByRole("region", { name: "Webhooks" });
}

const bodyOf = (method: string, route: string) =>
  JSON.parse(api.callsTo(method, route).at(-1)?.init.body as string) as unknown;

describe("webhooks", () => {
  it("explains itself and starts empty", async () => {
    const section = await openSettings();
    expect(within(section).getByText(WEBHOOKS_HINT)).toBeVisible();
    expect(
      await within(section).findByText("No webhooks. Nothing leaves Nightloom for this case."),
    ).toBeVisible();
  });

  it("adds a webhook and shows its secret once", async () => {
    const created = { ...makeWebhook({ format: "json" }), secret: "whsec_abc123" };
    api.on("POST", url, () => json(created, 201));
    const section = await openSettings();
    await within(section).findByText(/No webhooks/);
    // Some checks happen before anything is sent.
    await userEvent.click(within(section).getByRole("button", { name: "Add webhook" }));
    expect(within(section).getByRole("alert")).toHaveTextContent("Give the URL to send to.");

    await userEvent.type(
      within(section).getByLabelText("URL"),
      "https://hooks.slack.com/services/T/B/x",
    );
    await userEvent.selectOptions(within(section).getByLabelText("Send as"), "slack");
    await userEvent.click(
      within(section).getByRole("checkbox", { name: "A profile or pattern run ended" }),
    );
    await userEvent.click(within(section).getByRole("button", { name: "Add webhook" }));
    expect(bodyOf("POST", url)).toEqual({
      url: "https://hooks.slack.com/services/T/B/x",
      events: ["ct_alert.created", "scheduled_run.changed", "scan_run.ended"],
      format: "slack",
    });
    const dialog = await screen.findByRole("dialog", {
      name: "Signing secret for hooks.slack.com",
    });
    expect(dialog).toHaveAccessibleDescription(SECRET_HINT);
    expect(within(dialog).getByText("whsec_abc123")).toBeVisible();
    await userEvent.click(within(dialog).getByRole("button", { name: "Done" }));
    expect(screen.queryByText("whsec_abc123")).toBeNull();
    const item = within(section).getByRole("listitem", { name: "hooks.slack.com" });
    expect(within(item).getByText("https://hooks.slack.com/…")).toBeVisible();
  });

  it("shows the API's refusal", async () => {
    api.on("POST", url, () =>
      json(
        {
          detail:
            "Webhooks go to public addresses only. The operator can allow addresses on the same network with NIGHTLOOM_WEBHOOKS_ALLOW_PRIVATE.",
        },
        422,
      ),
    );
    const section = await openSettings();
    await within(section).findByText(/No webhooks/);
    await userEvent.type(within(section).getByLabelText("URL"), "https://10.0.0.5/hook");
    await userEvent.click(within(section).getByRole("button", { name: "Add webhook" }));
    expect(await within(section).findByRole("alert")).toHaveTextContent(
      "Webhooks go to public addresses only.",
    );
  });

  it("sends a test, pauses, lists deliveries and deletes", async () => {
    const hook = makeWebhook({
      last_delivery: {
        id: "d-1",
        event: "ct_alert.created",
        status: "failed",
        attempts: 5,
        response_status: null,
        error: "timeout",
        created_at: "2026-12-22T10:00:00Z",
        delivered_at: null,
      },
    });
    api.on("POST", `${url}/w-1/test`, () =>
      json(
        {
          id: "d-2",
          event: "webhook.test",
          status: "pending",
          attempts: 0,
          response_status: null,
          error: null,
          created_at: "2026-12-22T11:00:00Z",
          delivered_at: null,
        },
        202,
      ),
    );
    api.on("PATCH", `${url}/w-1`, () => json({ ...hook, enabled: false }));
    api.on("GET", `${url}/w-1/deliveries`, () => json({ items: [hook.last_delivery] }));
    api.on("DELETE", `${url}/w-1`, () => noContent());
    const section = await openSettings({ webhooks: [hook] });
    const item = await within(section).findByRole("listitem", { name: "hooks.slack.com" });
    expect(item).toHaveTextContent("last: Failed · no answer within 10 seconds");

    await userEvent.click(
      within(item).getByRole("button", { name: "Send a test to hooks.slack.com" }),
    );
    expect(await within(section).findByRole("status")).toHaveTextContent(
      "A test to hooks.slack.com is on its way",
    );
    await userEvent.click(within(item).getByRole("button", { name: "Pause hooks.slack.com" }));
    expect(bodyOf("PATCH", `${url}/w-1`)).toEqual({ enabled: false });
    expect(await within(item).findByText("Paused")).toBeVisible();

    await userEvent.click(within(item).getByRole("button", { name: "Deliveries" }));
    const list = await within(item).findByRole("list", { name: "Deliveries to hooks.slack.com" });
    expect(list).toHaveTextContent("New certificate alert");

    await userEvent.click(within(item).getByRole("button", { name: "Delete hooks.slack.com" }));
    await userEvent.click(
      within(
        screen.getByRole("dialog", { name: "Delete the webhook to hooks.slack.com?" }),
      ).getByRole("button", { name: "Delete" }),
    );
    await waitFor(() => {
      expect(within(section).queryByRole("listitem", { name: "hooks.slack.com" })).toBeNull();
    });
  });

  it("says when Nightloom paused a failing webhook, and hides the form when full", async () => {
    const hooks = Array.from({ length: 5 }, (_, i) =>
      makeWebhook({
        id: `w-${String(i)}`,
        host: `h${String(i)}.example.org`,
        enabled: i !== 0,
        disabled_reason: i === 0 ? "failing" : null,
      }),
    );
    const section = await openSettings({ webhooks: hooks });
    const first = await within(section).findByRole("listitem", { name: "h0.example.org" });
    expect(
      within(first).getByText("Paused by Nightloom: 10 deliveries in a row failed"),
    ).toBeVisible();
    expect(within(section).queryByRole("form", { name: "Add a webhook" })).toBeNull();
  });
});
