/**
 * Getting started in a case: what kind of thing a typed value is, and which
 * built-in profile looks it up. Plain words, one obvious next step.
 */
import type { ScanProfile } from "../../api/scans";
import type { EntityType } from "../../domain/entities";

/** The kinds the first-steps form offers, in order. */
export const START_KINDS = ["domain", "ip_address", "organization", "email"] as const;
export type StartKind = (typeof START_KINDS)[number];

export const START_KIND_LABELS: Readonly<Record<StartKind, string>> = {
  domain: "Domain",
  ip_address: "IP address",
  organization: "Company",
  email: "Email",
};

const IPV4 = /^\d{1,3}(?:\.\d{1,3}){3}$/;
const IPV6 = /^[0-9a-f]*:[0-9a-f:.]*:[0-9a-f:.]*$/i;
const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const DOMAIN = /^(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+[a-z][a-z0-9-]*[a-z0-9]\.?$/i;

/** The kind a typed value most likely is (anything else: a company name). */
export function detectKind(value: string): StartKind {
  const text = value.trim();
  if (IPV4.test(text) || IPV6.test(text)) return "ip_address";
  if (EMAIL.test(text)) return "email";
  if (DOMAIN.test(text)) return "domain";
  return "organization";
}

/** The built-in profile that looks up each type, when there is one. */
const LOOKUP_PROFILES: Readonly<Partial<Record<EntityType, string>>> = {
  domain: "quick-domain-recon",
  ip_address: "ip-network-context",
  netblock: "ip-network-context",
  asn: "ip-network-context",
};

/** The profile "look it up" runs for an entity of `type`, if it is installed and accepts it. */
export function lookupProfile(
  type: EntityType,
  profiles: readonly ScanProfile[],
): ScanProfile | null {
  const id = LOOKUP_PROFILES[type];
  return (
    profiles.find((profile) => profile.id === id && profile.input_types.includes(type)) ?? null
  );
}

/** "3 public sources" for a profile's Shuttles. */
export function sourcesText(profile: ScanProfile): string {
  const count = profile.shuttles.length - profile.missing_shuttles.length;
  return `${String(count)} public ${count === 1 ? "source" : "sources"}`;
}

export const FIRST_STEPS = [
  {
    title: "Add what you know",
    text: "A domain, an IP address, a company or an email address. Nightloom starts from there.",
  },
  {
    title: "Look it up",
    text: "One click asks public sources: DNS, registries, routing data. Nothing contacts the target.",
  },
  {
    title: "Follow the threads",
    text: "Click anything in the graph to see where it came from and what to look at next.",
  },
] as const;
