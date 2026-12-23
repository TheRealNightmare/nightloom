import { beforeEach, describe, expect, it, vi } from "vitest";

import { Nightloom } from "./api.js";
import { startPopup, type Deps, type Settings, type Tab } from "./ui.js";

const SERVER = "https://n.example.org";
const PNG = "data:image/png;base64,iVBORw==";

interface Call {
  method: string;
  path: string;
  body: unknown;
}

let calls: Call[];
let replies: Record<string, [number, unknown]>;
let stored: Settings | null;
let tab: Tab | null;
let selected: string;
let root: HTMLElement;
let deps: Deps;

function fetchImpl(url: string, init: RequestInit = {}): Promise<Response> {
  const method = init.method ?? "GET";
  const path = url.replace(`${SERVER}/api/v1`, "");
  const body: unknown = typeof init.body === "string" ? JSON.parse(init.body) : init.body;
  calls.push({ method, path, body });
  const reply = replies[`${method} ${path.split("?")[0] ?? ""}`];
  if (reply === undefined) return Promise.reject(new TypeError("Failed to fetch"));
  return Promise.resolve(new Response(JSON.stringify(reply[1]), { status: reply[0] }));
}

beforeEach(() => {
  calls = [];
  stored = { server: SERVER, token: "nlt_token" };
  tab = { id: 7, windowId: 3, url: "https://shop.example.org/deal?ref=me", title: "Great deal" };
  selected = "";
  replies = {
    "GET /api-tokens/current": [200, { display_name: "Ada Analyst" }],
    "GET /cases": [
      200,
      {
        items: [
          { id: "c1", title: "Phishing wave", my_role: "owner" },
          { id: "c2", title: "Fraud ring", my_role: "editor" },
        ],
      },
    ],
    "POST /cases/c1/entities": [201, { key: "k" }],
    "POST /cases/c2/entities": [201, { key: "k" }],
  };
  document.body.innerHTML = '<main id="app"></main>';
  root = document.getElementById("app")!;
  deps = {
    load: () => Promise.resolve(stored),
    save: vi.fn((settings: Settings) => {
      stored = settings;
      return Promise.resolve();
    }),
    forget: vi.fn(() => {
      stored = null;
      return Promise.resolve();
    }),
    allow: vi.fn(() => Promise.resolve(true)),
    activeTab: () => Promise.resolve(tab),
    selection: () => Promise.resolve(selected),
    capture: () => Promise.resolve(PNG),
    open: vi.fn(),
    client: (server, token) => new Nightloom(server, token, fetchImpl),
    now: () => new Date(2026, 11, 23, 9, 5, 7),
  };
});

async function settle(): Promise<void> {
  for (let round = 0; round < 10; round += 1)
    await new Promise((resolve) => setTimeout(resolve, 0));
}

function button(text: string): HTMLButtonElement {
  const found = [...root.querySelectorAll("button")].find((b) => b.textContent === text);
  if (!found) throw new Error(`no button “${text}” in: ${root.textContent}`);
  return found;
}

function field(label: string): HTMLInputElement | HTMLSelectElement {
  const tag = [...root.querySelectorAll("label")].find((l) => l.textContent === label);
  const id = tag?.getAttribute("for");
  const found = id ? root.ownerDocument.getElementById(id) : null;
  if (!found) throw new Error(`no field “${label}”`);
  return found as HTMLInputElement | HTMLSelectElement;
}

function status(): string {
  return root.querySelector('[role="status"]')?.textContent ?? "";
}

describe("the popup", () => {
  it("connects with a server and a token, asking only for that server", async () => {
    stored = null;
    await startPopup(root, deps);
    expect(root.textContent).toContain("Connect to Nightloom");
    field("Server").value = "nightloom.example.org";
    field("API token").value = "not-a-token";
    button("Connect").click();
    await settle();
    expect(root.querySelector('[role="alert"]')?.textContent).toContain("start with nlt_");

    field("Server").value = "n.example.org/some/page";
    field("API token").value = "nlt_token";
    button("Connect").click();
    await settle();
    expect(deps.allow).toHaveBeenCalledWith("https://n.example.org/*");
    expect(stored).toEqual({ server: SERVER, token: "nlt_token" });
    expect(root.textContent).toContain("Ada Analyst · n.example.org");
  });

  it("does not connect without permission to reach the server", async () => {
    stored = null;
    deps.allow = () => Promise.resolve(false);
    await startPopup(root, deps);
    field("Server").value = SERVER;
    field("API token").value = "nlt_token";
    button("Connect").click();
    await settle();
    expect(root.querySelector('[role="alert"]')?.textContent).toContain("needs your permission");
    expect(stored).toBeNull();
  });

  it("adds the page's domain and address to the chosen case", async () => {
    await startPopup(root, deps);
    const select = field("Case") as HTMLSelectElement;
    expect([...select.options].map((o) => o.text)).toEqual(["Phishing wave", "Fraud ring"]);
    select.value = "c2";
    select.dispatchEvent(new Event("change"));
    expect(stored?.caseId).toBe("c2");
    expect(root.textContent).toContain("Domain shop.example.org");
    expect(root.textContent).toContain("Page address https://shop.example.org/deal");

    replies["POST /cases/c2/entities"] = [200, { key: "k" }];
    button("Add to the case").click();
    await settle();
    const added = calls.filter((c) => c.method === "POST");
    expect(added.map((c) => c.body)).toEqual([
      {
        type: "domain",
        value: "shop.example.org",
        note: "Seen at https://shop.example.org/deal (browser extension)",
      },
      {
        type: "url",
        value: "https://shop.example.org/deal",
        note: "Seen at https://shop.example.org/deal (browser extension)",
      },
    ]);
    expect(status()).toBe("2 already in the case (seen again).");

    button("Open the case in Nightloom").click();
    expect(deps.open).toHaveBeenCalledWith(`${SERVER}/cases/c2/graph`);
  });

  it("finds entities in the selection and adds the ticked ones", async () => {
    replies["POST /cases/c1/extractions"] = [
      201,
      {
        findings: [
          { type: "domain", value: "evil.example", key: "a", written: "evil.example", context: "" },
          {
            type: "email",
            value: "a@evil.example",
            key: "b",
            written: "a@evil.example",
            context: "",
          },
        ],
        person_skipped: 1,
      },
    ];
    await startPopup(root, deps);
    button("Find entities in the selected text").click();
    await settle();
    expect(status()).toBe("Select some text on the page first.");

    selected = "  Mail a@evil.example about evil.example  ";
    button("Find entities in the selected text").click();
    await settle();
    expect(calls.at(-1)?.body).toEqual({
      text: "Mail a@evil.example about evil.example",
      use_ai: false,
    });
    expect(status()).toContain("Found 2. Tick what to add.");
    expect(status()).toContain("1 person-related value was left out");
    const boxes = [...root.querySelectorAll<HTMLInputElement>("input[type=checkbox]")];
    boxes.at(-1)!.checked = false; // keep the domain only
    button("Add the ticked ones").click();
    await settle();
    expect(calls.at(-1)?.body).toEqual({
      type: "domain",
      value: "evil.example",
      note: "Found in text selected on https://shop.example.org/deal (browser extension)",
    });
    expect(status()).toBe("Added 1.");
  });

  it("keeps a screenshot as evidence", async () => {
    replies["POST /cases/c1/evidence-items"] = [201, { id: "e1" }];
    await startPopup(root, deps);
    button("Keep a screenshot as evidence").click();
    await settle();
    const upload = calls.at(-1)!;
    expect(upload.path).toContain("filename=screenshot-shop.example.org-2026-12-23-090507.png");
    expect(decodeURIComponent(upload.path.replace(/\+/g, " "))).toContain(
      "Screenshot of https://shop.example.org/deal (“Great deal”), taken with the browser extension",
    );
    expect(upload.body).toBeInstanceOf(Blob);
    expect(status()).toBe("Kept as evidence, with its chain of custody.");

    replies["POST /cases/c1/evidence-items"] = [409, { detail: { message: "kept", id: "e1" } }];
    button("Keep a screenshot as evidence").click();
    await settle();
    expect(status()).toBe("The case keeps this exact screenshot already.");
  });

  it("says what it cannot do", async () => {
    tab = { id: 1, windowId: 1, url: "chrome://settings" };
    await startPopup(root, deps);
    expect(root.textContent).toContain("Only web pages (http and https) can be sent");

    replies["GET /cases"] = [200, { items: [{ id: "c9", title: "Viewing", my_role: "viewer" }] }];
    await startPopup(root, deps);
    expect(root.textContent).toContain("not an editor or owner of any open case");

    replies["POST /cases/c1/entities"] = [
      403,
      { detail: "This case does not allow person entities." },
    ];
    replies["GET /cases"] = [200, { items: [{ id: "c1", title: "A", my_role: "owner" }] }];
    tab = { id: 7, windowId: 3, url: "https://example.org/" };
    await startPopup(root, deps);
    button("Add to the case").click();
    await settle();
    expect(status()).toContain("Not added: example.org: This case does not allow person entities.");
  });

  it("forgets a token Nightloom no longer accepts", async () => {
    replies["GET /api-tokens/current"] = [401, { detail: "Not authenticated." }];
    await startPopup(root, deps);
    expect(deps.forget).toHaveBeenCalled();
    expect(root.textContent).toContain("Connect to Nightloom");
    expect(root.querySelector('[role="alert"]')?.textContent).toBe("Not authenticated.");
  });

  it("disconnects", async () => {
    await startPopup(root, deps);
    button("Disconnect").click();
    await settle();
    expect(stored).toBeNull();
    expect(root.textContent).toContain("Connect to Nightloom");
  });
});
