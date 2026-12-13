/** Links to the Evidence tab (kept apart from its texts, which load with the tab). */

export const EVIDENCE_PARAM = "entity";

/** The Evidence tab showing what is attached to one entity. */
export function evidencePath(caseId: string, key: string): string {
  return `/cases/${encodeURIComponent(caseId)}/evidence?${EVIDENCE_PARAM}=${encodeURIComponent(key)}`;
}
