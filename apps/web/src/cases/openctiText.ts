/** Fixed texts for OpenCTI: the admin page, and Settings → Send to OpenCTI. */
import type { OpenctiPush, OpenctiServer } from "../api/opencti";
import { reasonText as mispReasonText } from "./mispText";

export const PUSH_HINT =
  "Sends this case to an OpenCTI server as a STIX 2.1 bundle, the same as the STIX export: person-related data redacted unless you include it with a reason. OpenCTI imports it with its STIX import connector; pushing again updates the same objects, and entities you remove from the case later stay in OpenCTI.";

export const NO_SERVERS =
  "No OpenCTI server is connected. An admin can connect one under Admin → OpenCTI.";

export const SERVERS_HINT =
  "Case owners can push their cases to these servers. Each token is kept encrypted and only its first and last characters are shown. Use the API token of an OpenCTI user that may upload knowledge files; OpenCTI's STIX import connector (ImportFileStix), run automatically, turns them into knowledge.";

export const NOT_READY =
  "API tokens are kept encrypted with NIGHTLOOM_AI_SECRET, which is not set on this Nightloom. The operator can set it (make secrets writes one); until then no server can be added.";

export const TLS_HINT =
  "Leave this on. Turn it off only for a server on your own network with a self-signed certificate.";

const REASONS: Record<string, string> = {
  unauthorized: "the API token was refused",
  forbidden: "the token's user may not upload files",
  refused: "OpenCTI refused the request",
  not_opencti: "the answer did not come from OpenCTI",
  too_large: "the bundle is over 48 MB",
};

/** "the API token was refused", or the reasons OpenCTI pushes share with MISP. */
export function reasonText(reason: string): string {
  return REASONS[reason] ?? mispReasonText(reason);
}

/** "Connected · OpenCTI 6.9.4", "Testing…", "Failed: the API token was refused". */
export function serverState(server: OpenctiServer): string {
  switch (server.test_status) {
    case "ok":
      return server.version === null ? "Connected" : `Connected · OpenCTI ${server.version}`;
    case "testing":
      return "Testing…";
    case "failed":
      return `Failed: ${reasonText(server.test_error ?? "network")}`;
    default:
      return "Not tested";
  }
}

/** "Uploaded · 48 STIX objects", "Waiting for the worker…". */
export function pushState(push: OpenctiPush): string {
  switch (push.status) {
    case "queued":
      return "Waiting for the worker…";
    case "running":
      return "Sending…";
    case "failed":
      return `Failed: ${reasonText(push.error ?? "network")}`;
    default: {
      const count = push.objects ?? 0;
      return `Uploaded · ${count.toLocaleString("en")} STIX object${count === 1 ? "" : "s"}`;
    }
  }
}

export const pushing = (push: OpenctiPush) => push.status === "queued" || push.status === "running";
