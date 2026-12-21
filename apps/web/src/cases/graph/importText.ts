/** Fixed texts and wording of the "Import STIX bundle" dialog. */
import type { ImportSummary, StixImport } from "../../api/stixImports";

export const IMPORT_TITLE = "Import a STIX bundle";
export const IMPORT_INTRO =
  "Read a STIX 2.1 or 2.0 bundle from another tool, such as OpenCTI or MISP, or from a Nightloom export. Nothing is added until you choose what to add.";
export const IMPORT_RATING =
  "Each entity is added with the source “import:stix” and the rating the bundle gave it; from tools other than Nightloom that is F6, “cannot be judged”.";

const plural = (count: number, one: string, many: string) =>
  `${count.toLocaleString("en")} ${count === 1 ? one : many}`;

/** "Found 12 entities and 4 relationships in “report.json”." */
export function foundText(stixImport: StixImport): string {
  const { entities, relationships, name } = stixImport;
  if (entities.length === 0) return `Nothing in “${name}” can be added to a case.`;
  const parts = [plural(entities.length, "entity", "entities")];
  if (relationships.length > 0)
    parts.push(plural(relationships.length, "relationship", "relationships"));
  return `Found ${parts.join(" and ")} in “${name}”.`;
}

/** What was left out and why, one sentence each. */
export function leftOutText(summary: ImportSummary): string[] {
  const lines: string[] = [];
  const skipped = Object.entries(summary.skipped);
  if (skipped.length > 0) {
    const kinds = skipped
      .map(([kind, count]) => `${count.toLocaleString("en")} ${kind}`)
      .join(", ");
    lines.push(`Left out, as Nightloom does not keep them: ${kinds}.`);
  }
  if (summary.person_skipped > 0) {
    lines.push(
      `${plural(summary.person_skipped, "person-related entity was", "person-related entities were")} left out: this case does not allow them.`,
    );
  }
  if (summary.redacted > 0) {
    lines.push(
      `${plural(summary.redacted, "redacted entity was", "redacted entities were")} left out.`,
    );
  }
  if (summary.unreadable > 0) {
    lines.push(
      `${plural(summary.unreadable, "value could not be read", "values could not be read")} as an entity (an invalid address, say, or an indicator pattern that is not a plain value).`,
    );
  }
  if (summary.truncated) {
    lines.push(
      "The bundle holds more than one import offers: only the first 1,000 entities are listed.",
    );
  }
  return lines;
}

/** The add button's label. */
export function addLabel(entities: number, relationships: number): string {
  if (relationships === 0) return `Add ${plural(entities, "entity", "entities")}`;
  return `Add ${plural(entities, "entity", "entities")} and ${plural(relationships, "relationship", "relationships")}`;
}

/** What to say once added. */
export function importedText(stixImport: StixImport): string {
  const entities = stixImport.entities_added ?? 0;
  const relationships = stixImport.relationships_added ?? 0;
  const added =
    relationships === 0
      ? plural(entities, "entity", "entities")
      : `${plural(entities, "entity", "entities")} and ${plural(relationships, "relationship", "relationships")}`;
  return `Imported ${added} from “${stixImport.name}”.`;
}
