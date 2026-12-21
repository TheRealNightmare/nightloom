/** "Import a STIX bundle": upload, review what it holds, tick, add in one go. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { resetSchemaCache, type ApiGraph } from "../api/graph";
import type { StixImport } from "../api/stixImports";
import { MORE_STORAGE_KEY } from "../graph/preferences";
import { CASE_ID, makeEntity, serveCase } from "../test/caseFixtures";
import { clearCookies, FakeApi, json } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";
import { FakeSigma } from "../test/sigmaMock";

vi.mock("sigma", () => import("../test/sigmaMock"));

let api: FakeApi;
const path = `/cases/${CASE_ID}`;
const IMPORTS = `${path}/stix-imports`;
const KNOWN = makeEntity("domain", "example.org");
const GRAPH: ApiGraph = { nodes: [KNOWN], edges: [], truncated: false };

function stixImport(overrides: Partial<StixImport> = {}): StixImport {
  const entity = (type: "domain" | "ip_address" | "url", value: string) => ({
    key: `${type}:${value}`,
    type,
    value,
    person: false,
    admiralty: "F6",
    confidence: 0.5,
    note: "Imported from opencti.json",
  });
  return {
    id: "i-1",
    name: "opencti.json",
    sha256: "a".repeat(64),
    created_at: "2026-12-19T10:00:00Z",
    applied_at: null,
    entities: [
      entity("domain", "example.org"),
      entity("ip_address", "192.0.2.10"),
      entity("url", "https://example.org/login"),
    ],
    relationships: [
      {
        type: "RESOLVES_TO",
        source_key: "domain:example.org",
        target_key: "ip_address:192.0.2.10",
      },
    ],
    summary: {
      skipped: { malware: 2 },
      unreadable: 0,
      person_skipped: 1,
      redacted: 0,
      truncated: false,
    },
    entities_added: null,
    relationships_added: null,
    ...overrides,
  };
}

beforeEach(() => {
  api = new FakeApi().install();
  document.cookie = "nightloom_csrf=csrf-token";
  window.localStorage.setItem(MORE_STORAGE_KEY, "on");
  resetSchemaCache();
});

afterEach(() => {
  FakeSigma.reset();
  clearCookies();
  window.localStorage.clear();
});

async function openDialog() {
  serveCase(api, { graph: GRAPH });
  renderApp(`${path}/graph`);
  await userEvent.click(await screen.findByRole("button", { name: "Import STIX bundle" }));
  return screen.findByRole("dialog", { name: "Import a STIX bundle" });
}

async function chooseFile(dialog: HTMLElement, name = "opencti.json") {
  const file = new File(['{"type":"bundle","id":"bundle--1","objects":[]}'], name, {
    type: "application/json",
  });
  await userEvent.upload(within(dialog).getByLabelText("STIX bundle"), file);
  await userEvent.click(within(dialog).getByRole("button", { name: "Read the bundle" }));
}

describe("Import a STIX bundle", () => {
  it("shows what the bundle holds and adds the ticked entities", async () => {
    api.on("POST", `${IMPORTS}?filename=opencti.json`, () => json(stixImport(), 201));
    api.on("POST", `${IMPORTS}/i-1/apply`, () =>
      json(
        stixImport({
          applied_at: "2026-12-19T10:01:00Z",
          entities_added: 2,
          relationships_added: 1,
        }),
      ),
    );
    const dialog = await openDialog();
    await chooseFile(dialog);

    expect(await within(dialog).findByRole("status")).toHaveTextContent(
      "Found 3 entities and 1 relationship in “opencti.json”.",
    );
    expect(dialog).toHaveTextContent("Left out, as Nightloom does not keep them: 2 malware.");
    expect(dialog).toHaveTextContent(
      "1 person-related entity was left out: this case does not allow them.",
    );
    const list = within(dialog).getByRole("list", { name: "In the bundle" });
    expect(within(list).getAllByRole("listitem")[0]).toHaveTextContent(
      "example.org · already in the case · rated F6",
    );
    expect(
      within(dialog).getByRole("button", { name: "Add 3 entities and 1 relationship" }),
    ).toBeEnabled();

    await userEvent.click(within(list).getByRole("checkbox", { name: /example\.org\/login/ }));
    await userEvent.click(
      within(dialog).getByRole("button", { name: "Add 2 entities and 1 relationship" }),
    );
    await waitFor(() => {
      expect(api.callsTo("POST", `${IMPORTS}/i-1/apply`)).toHaveLength(1);
    });
    const sent = JSON.parse(api.callsTo("POST", `${IMPORTS}/i-1/apply`)[0]?.init.body as string);
    expect(sent).toEqual({ keys: ["domain:example.org", "ip_address:192.0.2.10"] });
    expect(
      await screen.findByText("Imported 2 entities and 1 relationship from “opencti.json”."),
    ).toBeVisible();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("drops relationships whose ends are not both ticked", async () => {
    api.on("POST", `${IMPORTS}?filename=opencti.json`, () => json(stixImport(), 201));
    const dialog = await openDialog();
    await chooseFile(dialog);
    const list = await within(dialog).findByRole("list", { name: "In the bundle" });
    await userEvent.click(within(list).getByRole("checkbox", { name: /192\.0\.2\.10/ }));
    expect(within(dialog).getByRole("button", { name: "Add 2 entities" })).toBeEnabled();
    await userEvent.click(within(dialog).getByRole("button", { name: "Choose none" }));
    expect(within(dialog).getByRole("button", { name: "Add 0 entities" })).toBeDisabled();
  });

  it("says why a file is not a bundle", async () => {
    api.on("POST", `${IMPORTS}?filename=notes.json`, () =>
      json({ detail: "This is not a STIX bundle: it has no “type”: “bundle”." }, 422),
    );
    const dialog = await openDialog();
    await chooseFile(dialog, "notes.json");
    expect(await within(dialog).findByRole("alert")).toHaveTextContent(
      "This is not a STIX bundle: it has no “type”: “bundle”.",
    );
    expect(within(dialog).getByRole("button", { name: "Read the bundle" })).toBeEnabled();
  });

  it("is not offered to viewers", async () => {
    serveCase(api, { graph: GRAPH, role: "viewer" });
    renderApp(`${path}/graph`);
    await screen.findByRole("button", { name: "Export" });
    expect(screen.queryByRole("button", { name: "Import STIX bundle" })).toBeNull();
  });
});
