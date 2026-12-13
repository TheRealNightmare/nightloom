/** Words and small pure helpers for "Find entities in text" (see ExtractDialog). */
import type { Finding } from "../../api/extractions";
import { ENTITY_TYPE_INFO, type EntityType } from "../../domain/entities";

export const EXTRACT_TITLE = "Find entities in text";
export const EXTRACT_INTRO =
  "Paste a report, a post or an email, in any language (Bangla too). Web addresses, " +
  "domains, IP addresses and the like are found at once; with AI, names too. Nothing is " +
  "added until you choose.";
export const EXTRACT_NONE = "Nothing that could be an entity was found in this text.";
const NOTE_MAX = 500;

/** What the AI checkbox offers, by whether the case allows person entities. */
export function aiLabel(allowPerson: boolean): string {
  return allowPerson
    ? "Also find names of organizations, people and places with AI"
    : "Also find names of organizations with AI";
}

export function aiPrivacy(allowPerson: boolean): string {
  return (
    "With AI, the first 20,000 characters of the text go to the AI provider you pick, " +
    "with your key, and nothing else of the case." +
    (allowPerson ? "" : " People and places are not looked for: this case does not allow them.")
  );
}

/** A type's name inside a sentence: "domains", but "IP addresses" and "URLs" keep capitals. */
function inSentence(label: string): string {
  const second = label.charAt(1);
  return second !== "" && second === second.toLowerCase()
    ? label.charAt(0).toLowerCase() + label.slice(1)
    : label;
}

/** "Found 5: 2 domains, 1 URL and 2 organizations." */
export function foundText(findings: readonly Finding[]): string {
  if (findings.length === 0) return EXTRACT_NONE;
  const counts = new Map<EntityType, number>();
  for (const finding of findings) counts.set(finding.type, (counts.get(finding.type) ?? 0) + 1);
  const parts = [...counts].map(([type, n]) => {
    const info = ENTITY_TYPE_INFO[type];
    return `${String(n)} ${inSentence(n === 1 ? info.label : info.plural)}`;
  });
  const list =
    parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts.at(-1) ?? ""}` : parts[0];
  return `Found ${String(findings.length)}: ${list ?? ""}.`;
}

export function personSkippedText(count: number): string | null {
  if (count === 0) return null;
  return `${String(count)} person-related ${
    count === 1 ? "value was" : "values were"
  } left out (email addresses, names): this case does not allow person entities.`;
}

/** The note saved with an entity added from the text: where it was found. */
export function noteFor(finding: Finding): string {
  const english = finding.english === null ? "" : ` (in English: ${finding.english})`;
  const note = `Found in pasted text${english}: “${finding.context}”`;
  return note.length <= NOTE_MAX ? note : `${note.slice(0, NOTE_MAX - 2)}…”`;
}

/** "Added 5 entities from the text; 2 were already in the case." */
export function addedText(added: number, existed: number, failed: number): string {
  const what = `${String(added + existed)} ${added + existed === 1 ? "entity" : "entities"}`;
  const parts = [`Added ${what} from the text`];
  if (existed > 0) {
    parts.push(`${String(existed)} ${existed === 1 ? "was" : "were"} already in the case`);
  }
  if (failed > 0) parts.push(`${String(failed)} could not be added`);
  return `${parts.join("; ")}.`;
}
