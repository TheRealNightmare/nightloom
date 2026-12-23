/** Wording and @mention parsing for comments on entities. */
import { MAX_MENTIONS, type CommentMember } from "../../api/comments";

export const NO_COMMENTS = "No comments yet.";
export const READ_ONLY_HINT = "Viewers can read comments; editors and owners write them.";

/** The members named in the body as "@Display Name", the longest names first. */
export function mentionedIn(body: string, members: CommentMember[]): string[] {
  return [...members]
    .sort((a, b) => b.display_name.length - a.display_name.length)
    .filter((member) => body.includes(`@${member.display_name}`))
    .slice(0, MAX_MENTIONS)
    .map((member) => member.user_id);
}

/** The "@query" being typed just before the caret, if any. */
export function mentionQuery(text: string, caret: number): { start: number; query: string } | null {
  const before = text.slice(0, caret);
  const at = before.lastIndexOf("@");
  if (at < 0) return null;
  if (at > 0 && !/\s/.test(before.charAt(at - 1))) return null;
  const query = before.slice(at + 1);
  if (query.length > 40 || /[\n@]/.test(query)) return null;
  return { start: at, query };
}
