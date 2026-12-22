/** Fixed texts for MISP: the admin page, and Settings → Send to MISP. */
import type { MispPush, MispServer } from "../api/misp";

export const PUSH_HINT =
  "Sends this case to a MISP server as one event, the same event as the MISP export: person-related data redacted unless you include it with a reason. Pushing again updates that event; entities you remove from the case later stay in MISP.";

export const NO_SERVERS =
  "No MISP server is connected. An admin can connect one under Admin → MISP.";

export const SERVERS_HINT =
  "Case owners can push their cases to these servers. Each key is kept encrypted and only its last characters are shown. Use the key of a MISP user that may add and edit events in its organisation.";

export const NOT_READY =
  "API keys are kept encrypted with NIGHTLOOM_AI_SECRET, which is not set on this Nightloom. The operator can set it (make secrets writes one); until then no server can be added.";

export const TLS_HINT =
  "Leave this on. Turn it off only for a server on your own network with a self-signed certificate.";

const REASONS: Record<string, string> = {
  tls: "its certificate was not accepted",
  timeout: "it did not answer in time",
  connect: "could not connect",
  network: "a network error",
  http_401: "the API key was refused",
  http_403: "the API key may not do this",
  http_404: "nothing answered at that address",
  not_misp: "the answer did not come from MISP",
  invalid_response: "the answer was not MISP's",
  no_secret: "NIGHTLOOM_AI_SECRET is not set",
  key_unreadable: "the key can't be read (NIGHTLOOM_AI_SECRET changed); enter it again",
  server_removed: "the server was removed",
  graph_unavailable: "the graph database was unavailable",
  too_large: "the event is over 64 MB",
  queue_unavailable: "the worker could not be reached",
};

/** "the API key was refused", or "HTTP 500" for codes without words. */
export function reasonText(reason: string): string {
  const known = REASONS[reason];
  if (known !== undefined) return known;
  return reason.startsWith("http_") ? `HTTP ${reason.slice(5)}` : reason;
}

/** "Connected · MISP 2.5.2", "Testing…", "Failed: the API key was refused". */
export function serverState(server: MispServer): string {
  switch (server.test_status) {
    case "ok":
      return server.version === null ? "Connected" : `Connected · MISP ${server.version}`;
    case "testing":
      return "Testing…";
    case "failed":
      return `Failed: ${reasonText(server.test_error ?? "network")}`;
    default:
      return "Not tested";
  }
}

/** "Added 12 attributes", "Updated 12 attributes", "Waiting for the worker…". */
export function pushState(push: MispPush): string {
  switch (push.status) {
    case "queued":
      return "Waiting for the worker…";
    case "running":
      return "Sending…";
    case "failed":
      return `Failed: ${reasonText(push.error ?? "network")}`;
    default: {
      const count = push.attributes ?? 0;
      const what = `${count.toLocaleString("en")} attribute${count === 1 ? "" : "s"}`;
      return `${push.action === "updated" ? "Updated" : "Added"} · ${what}`;
    }
  }
}

export const pushing = (push: MispPush) => push.status === "queued" || push.status === "running";
