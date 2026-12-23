/** Wording and links for the mentions inbox. */
export const MENTIONS_HINT =
  "Comments where someone mentioned you, newest first, from cases you're still a member of.";
export const NO_MENTIONS = "No one has mentioned you yet.";

export function graphLinkFor(caseId: string, entityKey: string): string {
  return `/cases/${encodeURIComponent(caseId)}/graph?${new URLSearchParams({ entity: entityKey }).toString()}`;
}
