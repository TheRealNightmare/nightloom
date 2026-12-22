/** Fixed texts for patterns: their steps, and pattern runs in the Jobs panel. */
import type { PatternStep, StepInput } from "../../api/patterns";
import type { ScanRun } from "../../api/scans";
import { ENTITY_TYPE_INFO } from "../../domain/entities";

export const STEP_INPUT_LABELS: Record<StepInput, string> = {
  start: "The entities it starts on",
  previous: "What the previous step found",
  found: "What every earlier step found",
};

/** "on what step 1 found (domains)". */
export function stepOnText(step: PatternStep, index: number): string {
  const where =
    step.on === "start"
      ? "on the starting entities"
      : step.on === "previous"
        ? `on what step ${String(index)} found`
        : index === 1
          ? "on what step 1 found"
          : `on what steps 1–${String(index)} found`;
  // "Domains" → "domains", but "IP addresses" and "ASNs" keep their capitals.
  const types = step.types.map((type) => {
    const plural = ENTITY_TYPE_INFO[type].plural;
    return plural.charAt(1) === plural.charAt(1).toLowerCase()
      ? plural.charAt(0).toLowerCase() + plural.slice(1)
      : plural;
  });
  return types.length > 0 ? `${where} (${types.join(", ")})` : where;
}

/** "Pattern · step 2 of 3", or null for a profile run. */
export function patternRunText(run: ScanRun): string | null {
  if (run.pattern !== true || run.steps === undefined || run.step === undefined) return null;
  return `Pattern · step ${String(run.step + 1)} of ${String(run.steps)}`;
}

/** Why a pattern run left something out, or null. */
export function patternCappedText(run: ScanRun): string | null {
  if (run.pattern !== true) return null;
  if (run.capped === "jobs") {
    return `Reached the limit of ${String(run.max_jobs)} jobs, so later steps were not planned.`;
  }
  if (run.capped === "entities") {
    return `A step found more than ${String(run.max_entities)} entities and ran on the first ${String(run.max_entities)}.`;
  }
  return null;
}
