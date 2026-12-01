/**
 * Words for the Changes tab: the time window it asks for, and a sentence for
 * each change. Pure functions, unit-tested without a DOM.
 */
import type { Change, ChangeKind } from "../api/changes";
import type { Member } from "../api/cases";
import { ENTITY_TYPE_INFO, isEntityType, relationLabel } from "../domain/entities";
import { sourceGroup } from "../graph/filters";

/**
 * `?entity=<key>`: on the Changes tab, only that entity's changes; on the
 * Graph tab, select it once the graph is loaded.
 */
export const ENTITY_PARAM = "entity";

/** The Changes tab for one entity. */
export function entityChangesPath(caseId: string, key: string): string {
  return `/cases/${encodeURIComponent(caseId)}/changes?${ENTITY_PARAM}=${encodeURIComponent(key)}`;
}

export const CHANGE_RANGES = ["24h", "7d", "30d", "all", "custom"] as const;
export type ChangeRange = (typeof CHANGE_RANGES)[number];

export const RANGE_LABELS: Readonly<Record<ChangeRange, string>> = {
  "24h": "Last 24 hours",
  "7d": "Last 7 days",
  "30d": "Last 30 days",
  all: "All time",
  custom: "Between dates",
};

export const KIND_LABELS: Readonly<Record<ChangeKind, string>> = {
  entity_added: "Entities added",
  relationship_added: "Relationships added",
  property_changed: "Properties changed",
};

const HOUR_MS = 3600 * 1000;
const DAY_MS = 24 * HOUR_MS;
const RANGE_MS: Readonly<Partial<Record<ChangeRange, number>>> = {
  "24h": DAY_MS,
  "7d": 7 * DAY_MS,
  "30d": 30 * DAY_MS,
};
const DAY = /^\d{4}-\d{2}-\d{2}$/;

export function isChangeRange(value: unknown): value is ChangeRange {
  return typeof value === "string" && (CHANGE_RANGES as readonly string[]).includes(value);
}

function dayStart(day: string | null | undefined): number | null {
  if (!day || !DAY.test(day)) return null;
  const at = Date.parse(`${day}T00:00:00Z`);
  return Number.isFinite(at) ? at : null;
}

/**
 * The `since` / `until` instants for a range; `custom` takes whole days (UTC),
 * `to` included. A missing end is open.
 */
export function changeWindow(
  range: ChangeRange,
  now: number,
  from?: string | null,
  to?: string | null,
): { since: string | null; until: string | null } {
  const span = RANGE_MS[range];
  if (span !== undefined) return { since: new Date(now - span).toISOString(), until: null };
  if (range === "all") return { since: null, until: null };
  const start = dayStart(from);
  const end = dayStart(to);
  return {
    since: start === null ? null : new Date(start).toISOString(),
    until: end === null ? null : new Date(end + DAY_MS).toISOString(),
  };
}

/** `domain:example.org` → `example.org`; `username:github:someone` → `github:someone`. */
export function keyValue(key: string): string {
  const at = key.indexOf(":");
  return at === -1 ? key : key.slice(at + 1);
}

/** An entity type's label, or the raw type for one this build does not know. */
export function typeLabel(type: string): string {
  return isEntityType(type) ? ENTITY_TYPE_INFO[type].label : type.replaceAll("_", " ");
}

const MAX_VALUE = 120;

/** A property value for a sentence: lists joined, long text cut, nothing as "none". */
export function formatChangeValue(value: unknown): string {
  let text: string;
  if (value === null || value === undefined) text = "none";
  else if (typeof value === "string") text = value;
  else if (typeof value === "number" || typeof value === "boolean") text = String(value);
  else if (Array.isArray(value)) {
    text = value.length === 0 ? "none" : value.map((item) => formatChangeValue(item)).join(", ");
  } else text = JSON.stringify(value);
  return text.length > MAX_VALUE ? `${text.slice(0, MAX_VALUE - 1)}…` : text;
}

/** Who made a change: a Shuttle's name, or the member (else "someone"). */
export function changeAuthor(change: Change, members: readonly Member[]): string {
  if (change.source !== "manual") return sourceGroup(change.source);
  const member = members.find((candidate) => candidate.user_id === change.actor_id);
  return member ? member.display_name || member.email : "someone";
}

export interface ChangeSentence {
  /** What happened, for example "Added" or "registrar changed". */
  action: string;
  /** The entity (or the relationship's source) it happened to. */
  subject: string;
  /** The rest: the type, the relationship and its target, the values. */
  detail: string;
}

/** One change in words. */
export function describeChange(change: Change): ChangeSentence {
  const subject = keyValue(change.entity_key);
  switch (change.kind) {
    case "entity_added":
      return { action: "Added", subject, detail: typeLabel(change.entity_type) };
    case "relationship_added":
      return {
        action: "Linked",
        subject,
        detail: `${relationLabel(change.relationship_type ?? "")} ${keyValue(change.target_key ?? "")}`,
      };
    case "property_changed": {
      const name = (change.property ?? "").replaceAll("_", " ");
      const after = formatChangeValue(change.new_value);
      if (change.old_value === null || change.old_value === undefined) {
        return { action: `${name} set`, subject, detail: `to ${after}` };
      }
      return {
        action: `${name} changed`,
        subject,
        detail: `from ${formatChangeValue(change.old_value)} to ${after}`,
      };
    }
  }
}

/** The UTC day of an instant, `YYYY-MM-DD`, to group a list by. */
export function changeDay(iso: string): string {
  return new Date(iso).toISOString().slice(0, 10);
}

const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
] as const;

/** `2026-11-30` → "30 November 2026". */
export function dayHeading(day: string): string {
  const [year, month, date] = day.split("-").map(Number);
  return `${String(date)} ${MONTHS[(month ?? 1) - 1] ?? ""} ${String(year)}`;
}

/** "3 entities added · 1 relationship added · 2 properties changed". */
export function countsSummary(counts: Readonly<Record<ChangeKind, number>>): string {
  const words: Record<ChangeKind, [string, string]> = {
    entity_added: ["entity added", "entities added"],
    relationship_added: ["relationship added", "relationships added"],
    property_changed: ["property changed", "properties changed"],
  };
  return (Object.keys(words) as ChangeKind[])
    .map((kind) => {
      const count = counts[kind];
      const [one, many] = words[kind];
      return `${count.toLocaleString("en")} ${count === 1 ? one : many}`;
    })
    .join(" · ");
}
