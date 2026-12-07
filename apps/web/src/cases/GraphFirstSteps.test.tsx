/** An empty case's first steps, and the "What next?" card of a selected entity. */
import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { resetSchemaCache } from "../api/graph";
import { resetProfileCache } from "../api/scans";
import { CASE_ID, makeEntity, makeRun, serveCase } from "../test/caseFixtures";
import { clearCookies, FakeApi, json } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";
import { FakeSigma, waitForSigma } from "../test/sigmaMock";
import { PERSON_KIND_REASON } from "./graph/FirstSteps";

vi.mock("sigma", () => import("../test/sigmaMock"));

let api: FakeApi;
const path = `/cases/${CASE_ID}`;
const entityPath = (key: string) => `${path}/entities/${encodeURIComponent(key)}`;

beforeEach(() => {
  api = new FakeApi().install();
  document.cookie = "nightloom_csrf=csrf-token";
  resetSchemaCache();
  resetProfileCache();
});

afterEach(() => {
  FakeSigma.reset();
  clearCookies();
});

type ServeOptions = Parameters<typeof serveCase>[1];

async function openGraph(options: ServeOptions = {}) {
  serveCase(api, options);
  renderApp(`${path}/graph`);
  return screen.findByRole("form", { name: "Start the case" });
}

const bodyOf = (method: string, url: string): unknown =>
  JSON.parse(api.callsTo(method, url).at(-1)?.init.body as string);

describe("first steps", () => {
  it("adds a domain and looks it up with the quick profile", async () => {
    const created = makeEntity("domain", "example.org");
    api.on("POST", `${path}/entities`, () => json(created, 201));
    api.on("GET", entityPath(created.key), () => json({ ...created, neighbours: 0 }));
    api.on("POST", `${path}/scan-runs`, () => json(makeRun({ entities: 1 }), 201));
    const form = await openGraph();
    await userEvent.type(
      within(form).getByLabelText("What do you want to look into?"),
      "example.org",
    );
    expect(within(form).getByRole("button", { name: "Domain" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(form).toHaveTextContent("This looks like a domain.");
    expect(await within(form).findByText(/Looking it up runs “Quick domain recon”/)).toBeVisible();

    await userEvent.click(within(form).getByRole("button", { name: "Add and look it up" }));
    expect(bodyOf("POST", `${path}/entities`)).toEqual({
      type: "domain",
      value: "example.org",
      note: null,
    });
    expect(bodyOf("POST", `${path}/scan-runs`)).toMatchObject({
      profile_id: "quick-domain-recon",
      entity_keys: [created.key],
    });
    // The graph takes over, with the new entity.
    await waitForSigma();
    expect(screen.queryByRole("form", { name: "Start the case" })).toBeNull();
    expect(await screen.findByText("1 entity, 0 relationships")).toBeVisible();
  });

  it("only adds a company (no profile looks one up), and lets the kind be changed", async () => {
    const created = makeEntity("organization", "Example Ltd");
    api.on("POST", `${path}/entities`, () => json(created, 201));
    api.on("GET", entityPath(created.key), () => json({ ...created, neighbours: 0 }));
    const form = await openGraph();
    const input = within(form).getByLabelText("What do you want to look into?");
    await userEvent.type(input, "Example Ltd");
    expect(within(form).getByRole("button", { name: "Company" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(within(form).queryByRole("button", { name: "Add and look it up" })).toBeNull();
    await userEvent.click(within(form).getByRole("button", { name: "Add it" }));
    expect(bodyOf("POST", `${path}/entities`)).toMatchObject({ type: "organization" });
    expect(api.callsTo("POST", `${path}/scan-runs`)).toHaveLength(0);
  });

  it("keeps a chosen kind, and refuses an email address without person entities", async () => {
    const form = await openGraph();
    await userEvent.type(
      within(form).getByLabelText("What do you want to look into?"),
      "ada@example.org",
    );
    expect(within(form).getByRole("alert")).toHaveTextContent(PERSON_KIND_REASON);
    await userEvent.click(within(form).getByRole("button", { name: "Add it" }));
    expect(api.callsTo("POST", `${path}/entities`)).toHaveLength(0);

    await userEvent.click(within(form).getByRole("button", { name: "Domain" }));
    expect(within(form).getByRole("button", { name: "Domain" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(within(form).queryByRole("alert")).toBeNull();
  });

  it("shows the API's refusal in the form", async () => {
    api.on("POST", `${path}/entities`, () =>
      json({ detail: [{ loc: ["body", "value"], msg: "Not a valid domain name." }] }, 422),
    );
    const form = await openGraph();
    await userEvent.type(
      within(form).getByLabelText("What do you want to look into?"),
      "nope.invalid",
    );
    await userEvent.click(await within(form).findByRole("button", { name: "Just add it" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent("Not a valid domain name.");
  });

  it("asks for something first", async () => {
    const form = await openGraph();
    await userEvent.click(await within(form).findByRole("button", { name: "Add and look it up" }));
    expect(within(form).getByRole("alert")).toHaveTextContent(/Type a domain/);
  });
});

describe("what next", () => {
  it("looks the selected entity up with one click", async () => {
    const apex = makeEntity("domain", "example.org");
    api.on("GET", entityPath(apex.key), () => json({ ...apex, neighbours: 0 }));
    api.on("POST", `${path}/scan-runs`, () => json(makeRun({ entities: 1 }), 201));
    serveCase(api, { graph: { nodes: [apex], edges: [], truncated: false } });
    renderApp(`${path}/graph`);
    const sigma = await waitForSigma();
    act(() => {
      sigma.emit("clickNode", { node: apex.key });
    });
    const card = await screen.findByRole("region", { name: "What next?" });
    await userEvent.click(await within(card).findByRole("button", { name: /^Look it up/ }));
    expect(bodyOf("POST", `${path}/scan-runs`)).toMatchObject({
      profile_id: "quick-domain-recon",
      entity_keys: [apex.key],
    });
    expect(await within(card).findByRole("status")).toHaveTextContent(
      "Started “Quick domain recon”. Its progress shows above the graph.",
    );
  });
});
