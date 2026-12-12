/** Words and small pure helpers for the AI summary panel (see SummaryPanel). */
import type { AiProvider } from "../../api/ai";
import type { AiSummary } from "../../api/aiSummaries";
import { formatTimestamp } from "../../domain/format";

export const SUMMARY_PRIVACY =
  "Sends this case's entities and relationships, but nothing person-related and not the " +
  "case's description, to the AI provider you pick, with your own key. Everyone in the case " +
  "sees the summary.";
export const SUMMARY_NO_PROVIDER = "To summarize this case, first add an AI provider.";
export const SUMMARY_LOCAL_ONLY =
  "This case allows only local AI models, and you have none with a model chosen. " +
  "An owner can change that in the case's settings.";
export const SUMMARY_CANNOT_ASK = "Editors and owners can ask for a summary.";
export const SUMMARY_NONE = "No summary yet.";
export const SUMMARY_TRUNCATED =
  "The case was too large to send whole: its most often seen entities went first.";
export const SUMMARY_DISCLAIMER =
  "Written by an AI model from the case's data: check anything important against the graph.";

export type SummaryBlock =
  | { kind: "heading"; text: string }
  | { kind: "list"; items: string[] }
  | { kind: "paragraph"; text: string };

/** Drops Markdown emphasis and code marks; the text is shown as plain text, never as HTML. */
function plain(text: string): string {
  return text.replace(/\*\*|__|`/g, "").trim();
}

/**
 * The model's answer as headings, bullet lists and paragraphs. Only "#" headings
 * and "-"/"*"/"1." bullets are understood; everything else is a paragraph.
 */
export function summaryBlocks(text: string): SummaryBlock[] {
  const blocks: SummaryBlock[] = [];
  let paragraph: string[] = [];
  const endParagraph = () => {
    if (paragraph.length > 0) blocks.push({ kind: "paragraph", text: paragraph.join(" ") });
    paragraph = [];
  };
  for (const raw of text.split("\n")) {
    const line = raw.trim();
    if (line === "") {
      endParagraph();
      continue;
    }
    const heading = /^#{1,6}\s+(.+)$/.exec(line);
    const bullet = /^(?:[-*•]|\d+[.)])\s+(.+)$/.exec(line);
    if (heading?.[1] !== undefined) {
      endParagraph();
      blocks.push({ kind: "heading", text: plain(heading[1]) });
    } else if (bullet?.[1] !== undefined) {
      endParagraph();
      const last = blocks.at(-1);
      if (last?.kind === "list") last.items.push(plain(bullet[1]));
      else blocks.push({ kind: "list", items: [plain(bullet[1])] });
    } else {
      paragraph.push(plain(line));
    }
  }
  endParagraph();
  return blocks;
}

const count = (n: number, one: string, many: string) =>
  `${n.toLocaleString("en")} ${n === 1 ? one : many}`;

/** "OpenAI · gpt-4.1-mini" (with "on your network" for a local server). */
export function modelText(summary: AiSummary): string {
  return `${summary.preset_title} · ${summary.model}${summary.local ? " (on your network)" : ""}`;
}

/** Who wrote it, with what and when. */
export function bylineText(summary: AiSummary): string {
  const who = summary.requested_by_name ?? "a former member";
  return `Asked for by ${who} with ${modelText(summary)}, ${formatTimestamp(
    summary.finished_at ?? summary.created_at,
  )}.`;
}

/** What it is based on. */
export function basisText(summary: AiSummary): string {
  const sent = `Based on ${count(summary.entities_sent, "entity", "entities")} and ${count(
    summary.relationships_sent,
    "relationship",
    "relationships",
  )}`;
  if (summary.person_skipped === 0) return `${sent}.`;
  return `${sent}; ${count(summary.person_skipped, "person-related entity was", "person-related entities were")} left out.`;
}

export function pendingText(summary: AiSummary): string {
  return summary.status === "queued"
    ? `Waiting to write the summary with ${modelText(summary)}…`
    : `Writing the summary with ${modelText(summary)}… This can take a minute.`;
}

export const isPending = (summary: AiSummary) =>
  summary.status === "queued" || summary.status === "running";

/** Providers that can write a summary here: a model chosen, and local if the case says so. */
export function usableProviders(providers: AiProvider[], localOnly: boolean): AiProvider[] {
  return providers.filter((p) => p.model !== null && (!localOnly || p.local));
}

/** "Work (OpenAI · gpt-4.1-mini)". */
export function providerOption(provider: AiProvider): string {
  const name =
    provider.label === provider.preset_title
      ? provider.label
      : `${provider.label} (${provider.preset_title})`;
  return `${name} · ${provider.model ?? "no model"}`;
}
