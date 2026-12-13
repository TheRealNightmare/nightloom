/** Words and small pure helpers for the Evidence tab (see EvidenceTab). */
import type { ChainCheck, CustodyEvent, EvidenceItem } from "../api/custody";

export { EVIDENCE_PARAM } from "./evidencePath";

export const EVIDENCE_INTRO =
  "Files kept with this case, each named by its SHA-256 and with a chain of custody: who " +
  "added, opened, checked or removed it, and when. Nightloom never opens or runs a file.";
export const EVIDENCE_NONE = "No evidence yet.";
export const UPLOAD_HINT =
  "PDF, images, text, CSV, JSON, email (.eml), HTML, Word, Excel or OpenDocument, up to 25 MB.";
export const CUSTODY_INTRO =
  "Every event is chained to the one before by its SHA-256, like the audit log: changing or " +
  "removing one breaks the chain from there on.";

/** "report.pdf", or "Screenshot of https://example.org/login" for a captured one. */
export function itemName(item: EvidenceItem): string {
  if (item.filename !== null) return item.filename;
  if (item.kind === "screenshot") {
    const value = item.entity_key?.split(":").slice(1).join(":");
    return value ? `Screenshot of ${value}` : "Screenshot";
  }
  return `${item.sha256.slice(0, 12)}…`;
}

/** "12 KB", "3.4 MB". */
export function sizeText(bytes: number | null): string {
  if (bytes === null) return "size not recorded";
  if (bytes < 1024) return `${String(bytes)} bytes`;
  if (bytes < 1024 * 1024) return `${String(Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

/** The entity's value from its key ("domain:example.org" → "example.org"). */
export function entityValue(key: string): string {
  return key.split(":").slice(1).join(":") || key;
}

/** One custody event in words: "Ada Analyst uploaded it (report.pdf, 12 KB)." */
export function custodyText(event: CustodyEvent): string {
  const who = event.actor_name.startsWith("system:shuttle:")
    ? `The ${event.actor_name.slice("system:shuttle:".length)} Shuttle`
    : event.actor_name;
  const d = event.details;
  const text = (key: string) => (typeof d[key] === "string" ? d[key] : null);
  switch (event.action) {
    case "captured":
      return `${who} captured it${text("entity_key") ? ` from ${entityValue(text("entity_key") ?? "")}` : ""}.`;
    case "uploaded": {
      const size = typeof d["size"] === "number" ? `, ${sizeText(d["size"])}` : "";
      return `${who} uploaded it (${text("filename") ?? "a file"}${size}).`;
    }
    case "accessed":
      return `${who} opened or downloaded it.`;
    case "attached":
      return `${who} attached it to ${entityValue(text("entity_key") ?? "an entity")}.`;
    case "detached":
      return `${who} detached it from ${entityValue(text("entity_key") ?? "an entity")}.`;
    case "described":
      return text("description")
        ? `${who} described it: “${text("description") ?? ""}”`
        : `${who} removed its description.`;
    case "verified":
      if (d["matches"] === true) return `${who} checked it: the file still matches its SHA-256.`;
      return d["problem"] === "missing"
        ? `${who} checked it: the file is missing from the store.`
        : `${who} checked it: the file no longer matches its SHA-256.`;
    case "removed":
      return `${who} removed the file${text("reason") ? `: “${text("reason") ?? ""}”` : "."}`;
  }
}

export function chainText(check: ChainCheck): string {
  if (check.events === 0) return "The custody log is empty.";
  if (check.ok) {
    return `Intact: ${String(check.events)} ${check.events === 1 ? "event" : "events"}, none changed or removed.`;
  }
  return `Broken at event ${String(check.first_broken_id ?? "?")}: an event was changed or removed after it was written. Tell your administrator.`;
}
