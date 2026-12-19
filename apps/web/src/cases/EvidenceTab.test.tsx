/** The Evidence tab: listing, uploading, checking, history, removal and the custody chain. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { CustodyEvent, EvidenceDetail, EvidenceItem } from "../api/custody";
import { downloader } from "../api/export";
import { CASE_ID, serveCase } from "../test/caseFixtures";
import { clearCookies, FakeApi, json } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";
import { BUNDLE_STARTED, EVIDENCE_NONE } from "./evidenceText";

let api: FakeApi;
const path = `/cases/${CASE_ID}`;
const ITEMS = `${path}/evidence-items`;
const SHA = "ab".repeat(32);

function item(overrides: Partial<EvidenceItem> = {}): EvidenceItem {
  return {
    id: "e-1",
    kind: "upload",
    sha256: SHA,
    filename: "report.pdf",
    content_type: "application/pdf",
    size: 12_288,
    description: "CERT report",
    entity_key: "domain:example.org",
    added_by: "u-1",
    added_by_name: "Ada Analyst",
    added_at: "2026-12-13T10:00:00Z",
    removed_at: null,
    inline: false,
    ...overrides,
  };
}

function event(overrides: Partial<CustodyEvent> = {}): CustodyEvent {
  return {
    id: 1,
    evidence_id: "e-1",
    evidence_label: "report.pdf",
    occurred_at: "2026-12-13T10:00:00Z",
    action: "uploaded",
    actor_user_id: "u-1",
    actor_name: "Ada Analyst",
    sha256: SHA,
    details: { filename: "report.pdf", size: 12_288 },
    hash: "cd".repeat(32),
    ...overrides,
  };
}

function detail(events: CustodyEvent[], overrides: Partial<EvidenceItem> = {}): EvidenceDetail {
  return { ...item(overrides), events };
}

let listed: EvidenceItem[];

beforeEach(() => {
  api = new FakeApi().install();
  document.cookie = "nightloom_csrf=csrf-token";
  listed = [item()];
});

afterEach(() => {
  clearCookies();
  vi.restoreAllMocks();
});

async function openTab(url = `${path}/evidence`, options: Parameters<typeof serveCase>[1] = {}) {
  serveCase(api, options);
  api.on("GET", ITEMS, () => json({ items: listed }));
  api.on("GET", `${path}/custody`, () =>
    json({ items: [event({ id: 2, action: "accessed", details: {} }), event()] }),
  );
  renderApp(url);
  return screen.findByRole("heading", { name: "Evidence", level: 2 });
}

describe("Evidence tab", () => {
  it("lists the case's evidence with its hash, size and entity", async () => {
    await openTab();
    const row = await screen.findByRole("listitem", { name: "report.pdf" });
    expect(within(row).getByRole("link", { name: "report.pdf" })).toHaveAttribute(
      "href",
      `/api/v1${ITEMS}/e-1/file`,
    );
    expect(row).toHaveTextContent("12 KB");
    expect(row).toHaveTextContent("by Ada Analyst");
    expect(row).toHaveTextContent(SHA);
    expect(within(row).getByRole("link", { name: "example.org" })).toHaveAttribute(
      "href",
      `${path}/graph?entity=domain%3Aexample.org`,
    );
    const log = await screen.findByRole("list", { name: "Custody log" });
    expect(log).toHaveTextContent("report.pdf: Ada Analyst uploaded it (report.pdf, 12 KB).");
    expect(log).toHaveTextContent("Ada Analyst opened or downloaded it.");
  });

  it("keeps an uploaded file and lists it again", async () => {
    api.on("POST", `${ITEMS}?filename=memo.txt&description=From+the+helpdesk`, () =>
      json(detail([event()], { id: "e-2", filename: "memo.txt" }), 201),
    );
    listed = [];
    await openTab();
    expect(await screen.findByText(EVIDENCE_NONE)).toBeVisible();
    const form = screen.getByRole("form", { name: "Keep a file as evidence" });
    const file = new File(["ফিশিং সতর্কতা"], "memo.txt", { type: "text/plain" });
    await userEvent.upload(within(form).getByLabelText("File"), file);
    await userEvent.type(
      within(form).getByLabelText("Description (optional)"),
      "From the helpdesk",
    );
    listed = [item({ id: "e-2", filename: "memo.txt" })];
    await userEvent.click(within(form).getByRole("button", { name: "Keep as evidence" }));
    const [call] = api.callsTo("POST", `${ITEMS}?filename=memo.txt&description=From+the+helpdesk`);
    expect(call?.init.body).toBe(file);
    expect(call?.headers["Content-Type"]).toBe("application/octet-stream");
    expect(await screen.findByRole("listitem", { name: "memo.txt" })).toBeVisible();
  });

  it("attaches uploads to the entity it was opened for", async () => {
    const filtered = `${ITEMS}?entity=domain%3Aexample.org`;
    api.on("GET", filtered, () => json({ items: listed }));
    api.on("POST", `${ITEMS}?filename=a.pdf&entity_key=domain%3Aexample.org`, () =>
      json(detail([event()]), 201),
    );
    await openTab(`${path}/evidence?entity=domain%3Aexample.org`);
    expect(await screen.findByText(/Evidence for/)).toHaveTextContent("Evidence for example.org");
    const form = screen.getByRole("form", { name: "Keep a file as evidence" });
    expect(within(form).getByLabelText("Attach to example.org")).toBeChecked();
    await userEvent.upload(
      within(form).getByLabelText("File"),
      new File(["%PDF-1.7"], "a.pdf", { type: "application/pdf" }),
    );
    await userEvent.click(within(form).getByRole("button", { name: "Keep as evidence" }));
    await waitFor(() => {
      expect(
        api.callsTo("POST", `${ITEMS}?filename=a.pdf&entity_key=domain%3Aexample.org`),
      ).toHaveLength(1);
    });
  });

  it("shows why a file was refused", async () => {
    api.on("POST", `${ITEMS}?filename=tool.pdf`, () =>
      json({ detail: "This is not a valid .pdf file." }, 415),
    );
    await openTab();
    const form = screen.getByRole("form", { name: "Keep a file as evidence" });
    await userEvent.upload(within(form).getByLabelText("File"), new File(["MZ"], "tool.pdf"));
    await userEvent.click(within(form).getByRole("button", { name: "Keep as evidence" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent(
      "This is not a valid .pdf file.",
    );
  });

  it("checks a file and shows its history", async () => {
    api.on("POST", `${ITEMS}/e-1/verify`, () => json({ matches: false }));
    api.on("GET", `${ITEMS}/e-1`, () =>
      json(
        detail([
          event({ id: 3, action: "verified", details: { matches: false, problem: "different" } }),
          event(),
        ]),
      ),
    );
    await openTab();
    const row = await screen.findByRole("listitem", { name: "report.pdf" });
    await userEvent.click(within(row).getByRole("button", { name: "Check the file" }));
    expect(await within(row).findByRole("status")).toHaveTextContent(
      "The file no longer matches its SHA-256, or is missing.",
    );
    await userEvent.click(within(row).getByRole("button", { name: "History" }));
    const history = await within(row).findByRole("list", { name: "History of report.pdf" });
    expect(history).toHaveTextContent(
      "Ada Analyst checked it: the file no longer matches its SHA-256.",
    );
  });

  it("lets owners remove a file with a reason", async () => {
    api.on("POST", `${ITEMS}/e-1/remove`, () =>
      json(detail([], { removed_at: "2026-12-13T11:00:00Z" })),
    );
    await openTab();
    const row = await screen.findByRole("listitem", { name: "report.pdf" });
    await userEvent.click(within(row).getByRole("button", { name: "Remove report.pdf" }));
    const dialog = screen.getByRole("dialog", { name: "Remove report.pdf?" });
    listed = [];
    await userEvent.type(within(dialog).getByLabelText("Reason"), "Wrong case.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
    expect(JSON.parse(api.callsTo("POST", `${ITEMS}/e-1/remove`)[0]?.init.body as string)).toEqual({
      reason: "Wrong case.",
    });
    expect(await screen.findByText(EVIDENCE_NONE)).toBeVisible();
  });

  it("lets viewers read and check, nothing more", async () => {
    await openTab(`${path}/evidence`, { role: "viewer" });
    const row = await screen.findByRole("listitem", { name: "report.pdf" });
    expect(screen.queryByRole("form", { name: "Keep a file as evidence" })).toBeNull();
    expect(within(row).queryByRole("button", { name: /^Remove/ })).toBeNull();
    expect(within(row).getByRole("button", { name: "Check the file" })).toBeVisible();
  });

  it("checks the chain of custody", async () => {
    api.on("GET", `${path}/custody/verify`, () =>
      json({ ok: false, events: 7, first_broken_id: 5 }),
    );
    await openTab();
    await userEvent.click(await screen.findByRole("button", { name: "Check the chain" }));
    expect(await screen.findByText(/Broken at event 5/)).toBeVisible();
  });

  it("lets owners download a bundle of the files they tick", async () => {
    const start = vi.spyOn(downloader, "start").mockImplementation(() => undefined);
    listed = [item(), item({ id: "e-2", filename: "shot.png", size: 2048, entity_key: null })];
    const BUNDLE = `${path}/evidence-bundle`;
    api.on("GET", `${BUNDLE}/check?item=e-2`, () =>
      json({ items: 1, bytes: 2048, max_items: 500, max_bytes: 1, exports_remaining: 9 }),
    );
    await openTab();
    await userEvent.click(await screen.findByRole("button", { name: "Download evidence bundle…" }));
    const dialog = await screen.findByRole("dialog", { name: "Download evidence bundle" });
    expect(await within(dialog).findByRole("status")).toHaveTextContent(
      "All 2 files, about 14 KB.",
    );
    await userEvent.click(within(dialog).getByRole("checkbox", { name: /report\.pdf/ }));
    expect(within(dialog).getByRole("status")).toHaveTextContent("1 of 2 files, about 2 KB.");
    await userEvent.click(within(dialog).getByRole("button", { name: "Download bundle" }));
    expect(start).toHaveBeenCalledWith(`/api/v1${BUNDLE}?item=e-2`);
    expect(await screen.findByText(BUNDLE_STARTED)).toBeVisible();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("shows why a bundle was refused, and starts nothing", async () => {
    const start = vi.spyOn(downloader, "start").mockImplementation(() => undefined);
    api.on("GET", `${path}/evidence-bundle/check`, () =>
      json({ detail: "You can start at most 10 exports every 10 minutes." }, 429),
    );
    await openTab();
    await userEvent.click(await screen.findByRole("button", { name: "Download evidence bundle…" }));
    const dialog = await screen.findByRole("dialog", { name: "Download evidence bundle" });
    await userEvent.click(await within(dialog).findByRole("button", { name: "Download bundle" }));
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "You can start at most 10 exports every 10 minutes.",
    );
    expect(start).not.toHaveBeenCalled();
  });

  it("offers bundles to owners only", async () => {
    await openTab(`${path}/evidence`, { role: "editor" });
    await screen.findByRole("listitem", { name: "report.pdf" });
    expect(screen.queryByRole("button", { name: "Download evidence bundle…" })).toBeNull();
  });
});
