/** Pure helpers: what a page offers to send, the server's address, file names. */

export type TargetType = "domain" | "ip_address" | "url";

export interface Target {
  type: TargetType;
  value: string;
  label: string;
}

export interface Page {
  /** The address without its query string and fragment, which often hold personal data. */
  url: string;
  title: string;
  host: string;
  targets: Target[];
}

const IPV4 = /^(?:\d{1,3}\.){3}\d{1,3}$/;
/** Nightloom keeps notes of at most 500 characters and descriptions of 1,000. */
export const NOTE_LENGTH = 500;
export const DESCRIPTION_LENGTH = 1000;
/** The longest text sent to "Find entities in text". */
export const TEXT_LENGTH = 50_000;

export function clip(text: string, length: number): string {
  return text.length <= length ? text : `${text.slice(0, length - 1)}…`;
}

/** What a tab can send: only web pages (http and https) can. */
export function pageOf(address: string | undefined, title = ""): Page | null {
  if (address === undefined) return null;
  let parsed: URL;
  try {
    parsed = new URL(address);
  } catch {
    return null;
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
  parsed.search = "";
  parsed.hash = "";
  parsed.username = "";
  parsed.password = "";
  const host = parsed.hostname.replace(/^\[|\]$/g, "");
  const url = parsed.toString();
  const targets: Target[] = [];
  if (IPV4.test(host) || host.includes(":")) {
    targets.push({ type: "ip_address", value: host, label: `IP address ${host}` });
  } else if (host.includes(".")) {
    targets.push({ type: "domain", value: host, label: `Domain ${host}` });
  }
  targets.push({ type: "url", value: url, label: `Page address ${url}` });
  return { url, title: title.trim(), host, targets };
}

export class ServerError extends Error {}

/**
 * The server's origin from what the user typed. HTTPS only, except on this
 * computer (localhost, 127.0.0.1) where a development server runs.
 */
export function normalizeServer(input: string): string {
  const text = input.trim();
  if (text === "") throw new ServerError("Enter your Nightloom server's address.");
  let parsed: URL;
  try {
    parsed = new URL(/^[a-z]+:\/\//i.test(text) ? text : `https://${text}`);
  } catch {
    throw new ServerError("That is not a web address.");
  }
  const local = parsed.hostname === "localhost" || parsed.hostname === "127.0.0.1";
  if (parsed.protocol !== "https:" && !(local && parsed.protocol === "http:")) {
    throw new ServerError("Use an https:// address (http:// works only for localhost).");
  }
  return parsed.origin;
}

/** The host permission to ask for: the server and nothing else. */
export function originPattern(server: string): string {
  return `${server}/*`;
}

function twoDigits(value: number): string {
  return String(value).padStart(2, "0");
}

export function screenshotName(page: Page, now: Date): string {
  const host = page.host.replace(/[^a-z0-9.-]/gi, "-");
  const date = `${now.getFullYear()}-${twoDigits(now.getMonth() + 1)}-${twoDigits(now.getDate())}`;
  const time = `${twoDigits(now.getHours())}${twoDigits(now.getMinutes())}${twoDigits(now.getSeconds())}`;
  return `screenshot-${host}-${date}-${time}.png`;
}

/** The bytes of a `data:` URL (what captureVisibleTab returns). */
export function bytesOf(dataUrl: string): Uint8Array {
  const comma = dataUrl.indexOf(",");
  if (!dataUrl.startsWith("data:") || comma < 0 || !dataUrl.slice(0, comma).endsWith(";base64")) {
    throw new Error("Not a base64 data URL.");
  }
  const binary = atob(dataUrl.slice(comma + 1));
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index += 1) bytes[index] = binary.charCodeAt(index);
  return bytes;
}
