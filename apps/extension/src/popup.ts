/** The popup's entry point: the real browser behind `Deps`. */
import { Nightloom } from "./api.js";
import { startPopup, type Deps, type Settings } from "./ui.js";

const KEY = "nightloom";

function isSettings(value: unknown): value is Settings {
  if (typeof value !== "object" || value === null) return false;
  const { server, token, caseId } = value as Record<string, unknown>;
  return (
    typeof server === "string" &&
    typeof token === "string" &&
    (caseId === undefined || typeof caseId === "string")
  );
}

const deps: Deps = {
  async load() {
    const stored = (await chrome.storage.local.get([KEY]))[KEY];
    return isSettings(stored) ? stored : null;
  },
  async save(settings) {
    await chrome.storage.local.set({ [KEY]: settings });
  },
  async forget() {
    await chrome.storage.local.remove([KEY]);
  },
  allow(pattern) {
    return chrome.permissions.request({ origins: [pattern] });
  },
  async activeTab() {
    const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
    return tab?.id === undefined
      ? null
      : {
          id: tab.id,
          windowId: tab.windowId,
          ...(tab.url === undefined ? {} : { url: tab.url }),
          ...(tab.title === undefined ? {} : { title: tab.title }),
        };
  },
  async selection(tabId) {
    const [frame] = await chrome.scripting.executeScript({
      target: { tabId },
      func: () => window.getSelection()?.toString() ?? "",
    });
    return typeof frame?.result === "string" ? frame.result : "";
  },
  capture(windowId) {
    return chrome.tabs.captureVisibleTab(windowId, { format: "png" });
  },
  open(url) {
    void chrome.tabs.create({ url });
  },
  client(server, token) {
    return new Nightloom(server, token);
  },
  now() {
    return new Date();
  },
};

const root = document.getElementById("app");
if (root !== null) void startPopup(root, deps);
