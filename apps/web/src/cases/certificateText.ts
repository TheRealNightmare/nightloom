/** Wording for Certificate Transparency monitoring (watches, alerts, audit events). */

const plural = (count: number, one: string, many: string) =>
  `${String(count)} ${count === 1 ? one : many}`;

/** "2 new certificates and 3 new names", "1 new certificate", "4 new names". */
export function newThings(certificates: number, names: number): string {
  const parts: string[] = [];
  if (certificates > 0) parts.push(plural(certificates, "new certificate", "new certificates"));
  if (names > 0) parts.push(plural(names, "new name", "new names"));
  return parts.length === 0 ? "nothing new" : parts.join(" and ");
}

/** "1 new lookalike domain", "3 new lookalike domains". */
export function newLookalikes(names: number): string {
  return names === 0
    ? "nothing new"
    : plural(names, "new lookalike domain", "new lookalike domains");
}

export const CT_WATCHES_HINT =
  "Nightloom asks crt.sh every hour for new certificates of these domains and their subdomains, " +
  "as a crt.sh job in your name. The first check records what exists; after that, new " +
  "certificates and names are added to the graph and shown as an alert on the Graph tab. " +
  "A lookalike watch asks once a day for other domains whose recent certificates contain the " +
  "domain's name (example in example-login.com); crt.sh is slow for such searches, so a day " +
  "can be missed.";

export const CT_KIND_LABELS = {
  domain: "New certificates (every hour)",
  keyword: "Lookalike domains in certificates (every day)",
} as const;

/** How a watch is named in the list and on its buttons. */
export function watchName(item: { domain: string; kind: "domain" | "keyword" }): string {
  return item.kind === "keyword" ? `${item.domain} lookalikes` : item.domain;
}

export const CT_NOT_IN_GRAPH_HINT =
  "Watch a domain that is in this case's graph (add it there first).";

/** One line on a watch's state, from its last check. */
export function watchStatus(item: {
  kind: "domain" | "keyword";
  keyword: string | null;
  checking: boolean;
  checked_at: string | null;
  baseline_at: string | null;
  problem_message: string | null;
}): string {
  if (item.problem_message !== null) return item.problem_message;
  if (item.checking) return "Checking now.";
  if (item.checked_at === null) return "First check within a minute.";
  if (item.baseline_at === null) return "Waiting for a first successful check.";
  if (item.kind === "keyword") {
    return `Watching daily for new domains in certificates that contain \u201c${item.keyword ?? ""}\u201d; they show as alerts on the Graph tab.`;
  }
  return "Watching: new certificates show as alerts on the Graph tab.";
}
