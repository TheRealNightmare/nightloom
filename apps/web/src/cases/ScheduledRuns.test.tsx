/** Settings → Scheduled runs: the list, pausing, resuming and removing. */
import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import { CASE_ID, makeSchedule, serveCase } from "../test/caseFixtures";
import { clearCookies, FakeApi, json, noContent } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";
import { SCHEDULES_HINT } from "./scheduleText";

let api: FakeApi;
const path = `/cases/${CASE_ID}`;

beforeEach(() => {
  api = new FakeApi().install();
  document.cookie = "nightloom_csrf=csrf-token";
});

afterEach(() => {
  clearCookies();
});

async function openSettings(schedules = [makeSchedule()]) {
  serveCase(api, { schedules });
  renderApp(`${path}/settings`);
  const section = await screen.findByRole("region", { name: "Scheduled runs" });
  return within(section);
}

describe("scheduled runs", () => {
  it("explains them and says when there are none", async () => {
    const section = await openSettings([]);
    expect(section.getByText(SCHEDULES_HINT)).toBeVisible();
    expect(await section.findByText("No profile runs are scheduled in this case.")).toBeVisible();
  });

  it("lists each schedule with its last run and a link to what changed", async () => {
    const section = await openSettings([
      makeSchedule({
        entity_keys: ["domain:example.org", "domain:www.example.org", "ip_address:192.0.2.1"],
        last_run: {
          id: "run-1",
          status: "finished",
          created_at: "2026-12-06T10:00:00Z",
          finished_at: "2026-12-06T10:05:00Z",
          changes: { entity_added: 2, relationship_added: 1, property_changed: 0 },
        },
      }),
      makeSchedule({
        id: "sched-2",
        every: "weekly",
        enabled: false,
        profile_name: "Exposure check",
      }),
      makeSchedule({ id: "sched-3", last_problem: "run_limit", profile_name: "Deep recon" }),
    ]);
    const daily = within(await section.findByRole("listitem", { name: "Quick recon every day" }));
    expect(daily.getByText("Active")).toBeVisible();
    expect(daily.getByText("On example.org, www.example.org and 1 more.")).toBeVisible();
    expect(
      daily.getByText(/Last run finished: 2 entities added · 1 relationship added/),
    ).toBeVisible();
    expect(daily.getByRole("link", { name: "See changes" })).toHaveAttribute(
      "href",
      `${path}/changes?range=custom&from=2026-12-06`,
    );
    expect(daily.getByText(/Next run/)).toBeVisible();
    const paused = within(section.getByRole("listitem", { name: "Exposure check every week" }));
    expect(paused.getByText("Paused")).toBeVisible();
    expect(paused.queryByText(/Next run/)).toBeNull();
    const stuck = within(section.getByRole("listitem", { name: "Deep recon every day" }));
    expect(stuck.getByText("Needs attention")).toBeVisible();
    expect(stuck.getByText(/tries again within the hour/)).toBeVisible();
  });

  it("pauses, resumes and removes", async () => {
    const user = userEvent.setup();
    const url = `${path}/scan-schedules/sched-1`;
    api
      .on("PATCH", url, (init) => {
        const { enabled } = JSON.parse(init.body as string) as { enabled: boolean };
        return json(makeSchedule({ enabled }));
      })
      .on("DELETE", url, () => noContent());
    const section = await openSettings();
    await user.click(await section.findByRole("button", { name: "Pause Quick recon every day" }));
    expect(await section.findByText("Paused")).toBeVisible();
    await user.click(section.getByRole("button", { name: "Resume Quick recon every day" }));
    expect(await section.findByText("Active")).toBeVisible();
    await user.click(section.getByRole("button", { name: "Remove Quick recon every day" }));
    const dialog = await screen.findByRole("dialog", { name: "Remove Quick recon, every day?" });
    await user.click(within(dialog).getByRole("button", { name: "Remove" }));
    expect(await section.findByText("No profile runs are scheduled in this case.")).toBeVisible();
    expect(api.callsTo("DELETE", url)).toHaveLength(1);
  });

  it("shows a refused change", async () => {
    const user = userEvent.setup();
    api.on("PATCH", `${path}/scan-schedules/sched-1`, () =>
      json({ detail: "The case is not open." }, 409),
    );
    const section = await openSettings();
    await user.click(await section.findByRole("button", { name: "Pause Quick recon every day" }));
    expect(await section.findByRole("alert")).toHaveTextContent("The case is not open.");
  });
});
