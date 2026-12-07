/**
 * Where entities are, for the case map. Nightloom does not geolocate: a
 * place is what a source recorded. A `country` property (an RIR's country for
 * a netblock or ASN, an organization's legal address) puts an entity in that
 * country; `latitude` and `longitude` (Location entities) put it on a point.
 */
import { ENTITY_TYPE_INFO, type EntityNode, type EntityType } from "../../domain/entities";

export interface PlacedCountry {
  /** ISO 3166-1 alpha-2, upper case. */
  code: string;
  nodes: readonly EntityNode[];
}

export interface PlacedPoint {
  node: EntityNode;
  longitude: number;
  latitude: number;
}

export interface Places {
  /** Most entities first, then by code. */
  countries: readonly PlacedCountry[];
  points: readonly PlacedPoint[];
  /** Entities with neither a country nor coordinates. */
  unplaced: number;
}

const COUNTRY = /^[A-Za-z]{2}$/;

/** The entity's two-letter country, upper case, or null. */
export function countryOf(node: EntityNode): string | null {
  const value = node.properties?.["country"];
  return typeof value === "string" && COUNTRY.test(value) ? value.toUpperCase() : null;
}

/** The entity's longitude and latitude, when both are numbers on Earth. */
export function coordinatesOf(node: EntityNode): { longitude: number; latitude: number } | null {
  const latitude = node.properties?.["latitude"];
  const longitude = node.properties?.["longitude"];
  if (typeof latitude !== "number" || typeof longitude !== "number") return null;
  if (!Number.isFinite(latitude) || !Number.isFinite(longitude)) return null;
  if (Math.abs(latitude) > 90 || Math.abs(longitude) > 180) return null;
  return { longitude, latitude };
}

export function placesOf(nodes: readonly EntityNode[]): Places {
  const byCountry = new Map<string, EntityNode[]>();
  const points: PlacedPoint[] = [];
  let unplaced = 0;
  for (const node of nodes) {
    if (node.group) continue;
    const code = countryOf(node);
    const at = coordinatesOf(node);
    if (code !== null) {
      const list = byCountry.get(code);
      if (list) list.push(node);
      else byCountry.set(code, [node]);
    }
    if (at !== null) points.push({ node, ...at });
    if (code === null && at === null) unplaced += 1;
  }
  const countries = [...byCountry.entries()]
    .map(([code, list]) => ({ code, nodes: list }))
    .sort((a, b) => b.nodes.length - a.nodes.length || a.code.localeCompare(b.code));
  return { countries, points, unplaced };
}

/** "Netblocks" → "netblocks", but "ASNs" and "URLs" keep their capitals. */
function lowerFirst(word: string): string {
  const second = word.charAt(1);
  return second !== "" && second === second.toLowerCase()
    ? word.charAt(0).toLowerCase() + word.slice(1)
    : word;
}

/** "3 netblocks, 1 organization": what a country holds, largest first. */
export function describeNodes(nodes: readonly EntityNode[]): string {
  const counts = new Map<EntityType, number>();
  for (const node of nodes) counts.set(node.type, (counts.get(node.type) ?? 0) + 1);
  return [...counts.entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([type, count]) => {
      const info = ENTITY_TYPE_INFO[type];
      return `${count.toLocaleString("en")} ${lowerFirst(count === 1 ? info.label : info.plural)}`;
    })
    .join(", ");
}

let regionNames: Intl.DisplayNames | null | undefined;

/** A country's name: the map's own, else the browser's, else the code. */
export function countryName(code: string, names: ReadonlyMap<string, string>): string {
  const own = names.get(code);
  if (own !== undefined) return own;
  if (regionNames === undefined) {
    try {
      regionNames = new Intl.DisplayNames(["en"], { type: "region" });
    } catch {
      regionNames = null;
    }
  }
  try {
    return regionNames?.of(code) ?? code;
  } catch {
    return code;
  }
}
