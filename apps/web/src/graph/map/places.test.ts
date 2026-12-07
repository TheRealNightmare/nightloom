import { describe, expect, it } from "vitest";

import type { EntityNode } from "../../domain/entities";
import { coordinatesOf, countryName, countryOf, describeNodes, placesOf } from "./places";

const node = (id: string, type: EntityNode["type"], properties?: EntityNode["properties"]) =>
  ({
    id,
    label: id,
    type,
    source: "test",
    first_seen: "2026-01-01T00:00:00Z",
    last_seen: "2026-01-01T00:00:00Z",
    confidence: 1,
    ...(properties ? { properties } : {}),
  }) satisfies EntityNode;

describe("places", () => {
  it("reads a two-letter country, upper case", () => {
    expect(countryOf(node("a", "netblock", { country: "de" }))).toBe("DE");
    expect(countryOf(node("b", "netblock", { country: "Germany" }))).toBeNull();
    expect(countryOf(node("c", "netblock", { country: 49 }))).toBeNull();
    expect(countryOf(node("d", "domain"))).toBeNull();
  });

  it("reads coordinates only when both are on Earth", () => {
    expect(coordinatesOf(node("a", "location", { latitude: 23.8, longitude: 90.4 }))).toEqual({
      latitude: 23.8,
      longitude: 90.4,
    });
    expect(coordinatesOf(node("b", "location", { latitude: 91, longitude: 0 }))).toBeNull();
    expect(coordinatesOf(node("c", "location", { latitude: 10 }))).toBeNull();
    expect(coordinatesOf(node("d", "location", { latitude: "10", longitude: 5 }))).toBeNull();
  });

  it("groups entities by country, most first, with points and the rest counted", () => {
    const places = placesOf([
      node("n1", "netblock", { country: "NL" }),
      node("n2", "asn", { country: "US" }),
      node("n3", "organization", { country: "us" }),
      node("l1", "location", { latitude: 23.8, longitude: 90.4, country: "BD" }),
      node("l2", "location", { latitude: 1, longitude: 2 }),
      node("d1", "domain"),
      node("d2", "domain"),
    ]);
    expect(places.countries.map((c) => [c.code, c.nodes.map((n) => n.id)])).toEqual([
      ["US", ["n2", "n3"]],
      ["BD", ["l1"]],
      ["NL", ["n1"]],
    ]);
    expect(places.points.map((p) => p.node.id)).toEqual(["l1", "l2"]);
    expect(places.unplaced).toBe(2);
  });

  it("describes what a place holds", () => {
    expect(
      describeNodes([
        node("a", "netblock"),
        node("b", "netblock"),
        node("c", "asn"),
        node("d", "organization"),
        node("e", "ip_address"),
        node("f", "ip_address"),
        node("g", "ip_address"),
      ]),
    ).toBe("3 IP addresses, 2 netblocks, 1 ASN, 1 organization");
  });

  it("names a country from the map, else the browser", () => {
    expect(countryName("DE", new Map([["DE", "Germany (map)"]]))).toBe("Germany (map)");
    expect(countryName("DE", new Map())).toBe("Germany");
  });
});
