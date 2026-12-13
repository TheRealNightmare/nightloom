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
    case "exported": {
      const bundle = text("bundle_sha256");
      const which =
        bundle === null ? "an evidence bundle" : `an evidence bundle (SHA-256 ${bundle})`;
      if (d["included"] !== false) return `${who} handed it over in ${which}.`;
      const why =
        d["problem"] === "missing"
          ? "it was missing from the store"
          : "it no longer matched its SHA-256";
      return `${who} downloaded ${which} without it: ${why}.`;
    }
  }
}

export const BUNDLE_INTRO =
  "One ZIP file with the chosen files, a manifest of their SHA-256s, the case's whole chain " +
  "of custody and a small script that checks it all. The bundle's own SHA-256 is recorded in " +
  "the chain of custody, so whoever receives it can compare.";
export const BUNDLE_STARTED =
  "Your evidence bundle is downloading. Its SHA-256 is in the chain of custody below.";
export const BUNDLE_TOO_MANY =
  "Choose at most 100 files, or leave out at most 100: a longer list does not fit in a link.";

/** "3 of 5 files, about 4.2 MB". Screenshots without a recorded size count as up to 5 MB. */
export function bundleSummary(chosen: readonly EvidenceItem[], total: number): string {
  if (chosen.length === 0) return "No files chosen.";
  const bytes = chosen.reduce((sum, item) => sum + (item.size ?? 5 * 1024 * 1024), 0);
  // "1 of 2 files": the noun goes with the total.
  const files = total === 1 ? "file" : "files";
  const count =
    chosen.length === total
      ? `All ${String(total)} ${files}`
      : `${String(chosen.length)} of ${String(total)} ${files}`;
  const unsized = chosen.some((item) => item.size === null);
  return `${count}, ${unsized ? "up to" : "about"} ${sizeText(bytes)}.`;
}

export function chainText(check: ChainCheck): string {
  if (check.events === 0) return "The custody log is empty.";
  if (check.ok) {
    return `Intact: ${String(check.events)} ${check.events === 1 ? "event" : "events"}, none changed or removed.`;
  }
  return `Broken at event ${String(check.first_broken_id ?? "?")}: an event was changed or removed after it was written. Tell your administrator.`;
}
