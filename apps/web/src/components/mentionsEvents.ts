/** Fired after mentions are read, so the user menu's count catches up. */
export const MENTIONS_CHANGED_EVENT = "nightloom:mentions-changed";

export function unreadLabel(count: number): string {
  return `${String(count)} unread mention${count === 1 ? "" : "s"}`;
}
