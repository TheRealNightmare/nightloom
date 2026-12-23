/**
 * The popup: connect to a Nightloom server with a token, then send the page
 * you are on to a case. Everything the browser does for it comes through
 * `Deps`, so tests can drive it without a browser.
 */
import { ApiError, Nightloom, type CaseChoice, type Finding } from "./api.js";
import {
  bytesOf,
  clip,
  DESCRIPTION_LENGTH,
  normalizeServer,
  NOTE_LENGTH,
  originPattern,
  pageOf,
  screenshotName,
  ServerError,
  TEXT_LENGTH,
  type Page,
} from "./page.js";

export interface Settings {
  server: string;
  token: string;
  caseId?: string;
}

export interface Tab {
  id: number;
  windowId: number;
  url?: string;
  title?: string;
}

export interface Deps {
  load: () => Promise<Settings | null>;
  save: (settings: Settings) => Promise<void>;
  forget: () => Promise<void>;
  /** Ask for access to the server's address only; false if the user said no. */
  allow: (pattern: string) => Promise<boolean>;
  activeTab: () => Promise<Tab | null>;
  selection: (tabId: number) => Promise<string>;
  /** A PNG of the visible part of the tab, as a data URL. */
  capture: (windowId: number) => Promise<string>;
  open: (url: string) => void;
  client: (server: string, token: string) => Nightloom;
  now: () => Date;
}

const TYPE_NAMES: Record<string, string> = {
  domain: "Domain",
  ip_address: "IP address",
  url: "Page address",
  email: "Email",
  asn: "AS number",
  netblock: "Netblock",
  phone: "Phone",
  username: "Username",
  crypto_wallet: "Wallet",
  organization: "Organization",
  person: "Person",
};

function typeName(type: string): string {
  return TYPE_NAMES[type] ?? type.replace(/_/g, " ");
}

function element<K extends keyof HTMLElementTagNameMap>(
  doc: Document,
  tag: K,
  options: { text?: string; className?: string; attrs?: Record<string, string> } = {},
  children: Node[] = [],
): HTMLElementTagNameMap[K] {
  const node = doc.createElement(tag);
  if (options.text !== undefined) node.textContent = options.text;
  if (options.className !== undefined) node.className = options.className;
  for (const [name, value] of Object.entries(options.attrs ?? {})) node.setAttribute(name, value);
  node.append(...children);
  return node;
}

function messageOf(error: unknown): string {
  if (error instanceof ApiError || error instanceof ServerError) return error.message;
  return "Something went wrong. Try again.";
}

let fieldCount = 0;
function nextId(prefix: string): string {
  fieldCount += 1;
  return `${prefix}-${fieldCount}`;
}

function checkboxList(
  doc: Document,
  label: string,
  items: { label: string; checked: boolean }[],
): { list: HTMLFieldSetElement; chosen: () => number[] } {
  const boxes: HTMLInputElement[] = [];
  const list = element(doc, "fieldset", { className: "choices" }, [
    element(doc, "legend", { text: label, className: "visually-hidden" }),
    ...items.map((item) => {
      const id = nextId("choice");
      const box = element(doc, "input", { attrs: { type: "checkbox", id } });
      box.checked = item.checked;
      boxes.push(box);
      return element(doc, "div", { className: "choice" }, [
        box,
        element(doc, "label", { text: item.label, attrs: { for: id } }),
      ]);
    }),
  ]);
  return {
    list,
    chosen: () => boxes.flatMap((box, index) => (box.checked ? [index] : [])),
  };
}

export async function startPopup(root: HTMLElement, deps: Deps): Promise<void> {
  const settings = await deps.load();
  if (settings === null) {
    showSetup(root, deps);
  } else {
    await showMain(root, deps, settings);
  }
}

/** First run: the server's address and a token from Nightloom's "API tokens" page. */
export function showSetup(root: HTMLElement, deps: Deps, error: string | null = null): void {
  const doc = root.ownerDocument;
  const serverId = nextId("server");
  const tokenId = nextId("token");
  const server = element(doc, "input", {
    attrs: {
      id: serverId,
      type: "text",
      inputmode: "url",
      autocomplete: "url",
      spellcheck: "false",
      placeholder: "https://nightloom.example.org",
      required: "",
    },
  });
  const token = element(doc, "input", {
    attrs: {
      id: tokenId,
      type: "password",
      autocomplete: "off",
      placeholder: "nlt_…",
      required: "",
    },
  });
  const status = element(doc, "p", { className: "error", attrs: { role: "alert" } });
  if (error !== null) status.textContent = error;
  const button = element(doc, "button", { text: "Connect", attrs: { type: "submit" } });
  const form = element(doc, "form", {}, [
    element(doc, "h1", { text: "Connect to Nightloom" }),
    element(doc, "p", {
      className: "hint",
      text: "In Nightloom, open your menu → API tokens, create a token, and paste it here.",
    }),
    element(doc, "label", { text: "Server", attrs: { for: serverId } }),
    server,
    element(doc, "label", { text: "API token", attrs: { for: tokenId } }),
    token,
    status,
    button,
  ]);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    button.disabled = true;
    status.textContent = "";
    void (async () => {
      try {
        const origin = normalizeServer(server.value);
        const secret = token.value.trim();
        if (!secret.startsWith("nlt_")) {
          throw new ServerError("That is not a Nightloom API token (they start with nlt_).");
        }
        if (!(await deps.allow(originPattern(origin)))) {
          throw new ServerError(`The extension needs your permission to reach ${origin}.`);
        }
        await deps.client(origin, secret).me();
        const saved: Settings = { server: origin, token: secret };
        await deps.save(saved);
        await showMain(root, deps, saved);
      } catch (caught: unknown) {
        status.textContent = messageOf(caught);
        button.disabled = false;
      }
    })();
  });
  root.replaceChildren(form);
}

/** Signed in: choose a case, then send the page, a selection or a screenshot. */
export async function showMain(root: HTMLElement, deps: Deps, settings: Settings): Promise<void> {
  const doc = root.ownerDocument;
  const client = deps.client(settings.server, settings.token);
  root.replaceChildren(element(doc, "p", { className: "hint", text: "Loading your cases…" }));
  let name: string;
  let cases: CaseChoice[];
  try {
    [{ displayName: name }, cases] = await Promise.all([client.me(), client.writableCases()]);
  } catch (caught: unknown) {
    if (caught instanceof ApiError && caught.status === 401) {
      await deps.forget();
      showSetup(root, deps, messageOf(caught));
      return;
    }
    root.replaceChildren(
      element(doc, "p", { className: "error", attrs: { role: "alert" }, text: messageOf(caught) }),
    );
    return;
  }

  const status = element(doc, "p", { className: "status", attrs: { role: "status" } });
  const say = (text: string, failed = false) => {
    status.textContent = text;
    status.className = failed ? "status error" : "status";
  };
  const disconnect = element(doc, "button", { text: "Disconnect", className: "link" });
  disconnect.addEventListener("click", () => {
    void deps.forget().then(() => {
      showSetup(root, deps);
    });
  });
  const header = element(doc, "header", {}, [
    element(doc, "p", {
      className: "hint",
      text: `${name} · ${new URL(settings.server).host}`,
    }),
    disconnect,
  ]);

  if (cases.length === 0) {
    root.replaceChildren(
      header,
      element(doc, "p", {
        text: "You are not an editor or owner of any open case, so there is nowhere to add to.",
      }),
    );
    return;
  }

  const caseId = nextId("case");
  const select = element(
    doc,
    "select",
    { attrs: { id: caseId } },
    cases.map((choice) =>
      element(doc, "option", { text: choice.title, attrs: { value: choice.id } }),
    ),
  );
  select.value = cases.some((choice) => choice.id === settings.caseId)
    ? (settings.caseId ?? "")
    : (cases[0]?.id ?? "");
  select.addEventListener("change", () => {
    void deps.save({ ...settings, caseId: select.value });
  });
  const openCase = element(doc, "button", {
    text: "Open the case in Nightloom",
    className: "link",
  });
  openCase.addEventListener("click", () => {
    deps.open(client.caseUrl(select.value));
  });

  const tab = await deps.activeTab();
  const page = pageOf(tab?.url, tab?.title);
  const sections: Node[] = [];
  if (tab === null || page === null) {
    sections.push(
      element(doc, "p", {
        className: "hint",
        text: "Only web pages (http and https) can be sent to Nightloom.",
      }),
    );
  } else {
    sections.push(
      pageSection(doc, client, () => select.value, page, say),
      selectionSection(doc, deps, client, () => select.value, tab, page, say),
      screenshotSection(doc, deps, client, () => select.value, tab, page, say),
    );
  }
  root.replaceChildren(
    header,
    element(doc, "label", { text: "Case", attrs: { for: caseId } }),
    select,
    ...sections,
    status,
    openCase,
  );
}

function pageSection(
  doc: Document,
  client: Nightloom,
  caseOf: () => string,
  page: Page,
  say: (text: string, failed?: boolean) => void,
): HTMLElement {
  const { list, chosen } = checkboxList(
    doc,
    "What to add",
    page.targets.map((target) => ({ label: target.label, checked: true })),
  );
  const button = element(doc, "button", { text: "Add to the case", attrs: { type: "button" } });
  button.addEventListener("click", () => {
    const targets = chosen().flatMap((index) => page.targets[index] ?? []);
    if (targets.length === 0) {
      say("Tick what to add first.", true);
      return;
    }
    button.disabled = true;
    const note = clip(`Seen at ${page.url} (browser extension)`, NOTE_LENGTH);
    void addAll(client, caseOf(), targets, note, say).finally(() => {
      button.disabled = false;
    });
  });
  return element(doc, "section", {}, [
    element(doc, "h2", { text: page.title === "" ? "This page" : clip(page.title, 120) }),
    list,
    button,
  ]);
}

async function addAll(
  client: Nightloom,
  caseId: string,
  items: { type: string; value: string }[],
  note: string,
  say: (text: string, failed?: boolean) => void,
): Promise<void> {
  let added = 0;
  let merged = 0;
  const failed: string[] = [];
  for (const item of items) {
    try {
      const result = await client.addEntity(caseId, item.type, item.value, note);
      if (result.created) added += 1;
      else merged += 1;
    } catch (caught: unknown) {
      failed.push(`${item.value}: ${messageOf(caught)}`);
    }
  }
  const parts: string[] = [];
  if (added > 0) parts.push(`Added ${added}.`);
  if (merged > 0) parts.push(`${merged} already in the case (seen again).`);
  if (failed.length > 0) parts.push(`Not added: ${failed.join(" ")}`);
  say(parts.join(" "), failed.length > 0);
}

function selectionSection(
  doc: Document,
  deps: Deps,
  client: Nightloom,
  caseOf: () => string,
  tab: Tab,
  page: Page,
  say: (text: string, failed?: boolean) => void,
): HTMLElement {
  const results = element(doc, "div");
  const button = element(doc, "button", {
    text: "Find entities in the selected text",
    attrs: { type: "button" },
  });
  button.addEventListener("click", () => {
    button.disabled = true;
    results.replaceChildren();
    void (async () => {
      try {
        const text = (await deps.selection(tab.id)).trim();
        if (text === "") {
          say("Select some text on the page first.", true);
          return;
        }
        const found = await client.findEntities(caseOf(), text.slice(0, TEXT_LENGTH));
        showFindings(doc, client, caseOf, page, found.findings, found.personSkipped, results, say);
      } catch (caught: unknown) {
        say(messageOf(caught), true);
      } finally {
        button.disabled = false;
      }
    })();
  });
  return element(doc, "section", {}, [
    element(doc, "h2", { text: "Selected text" }),
    button,
    results,
  ]);
}

function showFindings(
  doc: Document,
  client: Nightloom,
  caseOf: () => string,
  page: Page,
  findings: Finding[],
  personSkipped: number,
  into: HTMLElement,
  say: (text: string, failed?: boolean) => void,
): void {
  const skipped =
    personSkipped > 0
      ? ` ${personSkipped} person-related ${personSkipped === 1 ? "value was" : "values were"} left out: this case does not allow them.`
      : "";
  if (findings.length === 0) {
    say(`No entities found in the selection.${skipped}`);
    return;
  }
  say(`Found ${findings.length}. Tick what to add.${skipped}`);
  const { list, chosen } = checkboxList(
    doc,
    "Found in the selection",
    findings.map((finding) => ({
      label: `${typeName(finding.type)} ${finding.value}`,
      checked: true,
    })),
  );
  const add = element(doc, "button", { text: "Add the ticked ones", attrs: { type: "button" } });
  add.addEventListener("click", () => {
    const items = chosen().flatMap((index) => findings[index] ?? []);
    if (items.length === 0) {
      say("Tick what to add first.", true);
      return;
    }
    add.disabled = true;
    const note = clip(`Found in text selected on ${page.url} (browser extension)`, NOTE_LENGTH);
    void addAll(client, caseOf(), items, note, say).then(() => {
      into.replaceChildren();
    });
  });
  into.replaceChildren(list, add);
}

function screenshotSection(
  doc: Document,
  deps: Deps,
  client: Nightloom,
  caseOf: () => string,
  tab: Tab,
  page: Page,
  say: (text: string, failed?: boolean) => void,
): HTMLElement {
  const button = element(doc, "button", {
    text: "Keep a screenshot as evidence",
    attrs: { type: "button" },
  });
  button.addEventListener("click", () => {
    button.disabled = true;
    void (async () => {
      try {
        const bytes = bytesOf(await deps.capture(tab.windowId));
        const now = deps.now();
        const title = page.title === "" ? "" : ` (“${clip(page.title, 200)}”)`;
        const description = clip(
          `Screenshot of ${page.url}${title}, taken with the browser extension at ${now.toISOString()}.`,
          DESCRIPTION_LENGTH,
        );
        const kept = await client.keepFile(caseOf(), bytes, screenshotName(page, now), description);
        say(
          kept.kept
            ? "Kept as evidence, with its chain of custody."
            : "The case keeps this exact screenshot already.",
        );
      } catch (caught: unknown) {
        say(messageOf(caught), true);
      } finally {
        button.disabled = false;
      }
    })();
  });
  return element(doc, "section", {}, [
    element(doc, "h2", { text: "Screenshot" }),
    element(doc, "p", {
      className: "hint",
      text: "The visible part of the page, kept with its SHA-256 in the case's evidence.",
    }),
    button,
  ]);
}
