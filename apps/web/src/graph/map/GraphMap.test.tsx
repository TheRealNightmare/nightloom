/** The case map: what it shows and how choosing a place selects entities. */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { EntityNode } from "../../domain/entities";
import GraphMap from "./GraphMap";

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

const NODES = [
  node("192.0.2.0/24", "netblock", { country: "DE" }),
  node("AS64496", "asn", { country: "DE" }),
  node("Example Ltd", "organization", { country: "GB" }),
  node("Office", "location", { latitude: 23.78, longitude: 90.41 }),
  node("example.org", "domain"),
];

function renderMap(selected: ReadonlySet<string> = new Set(), nodes = NODES) {
  const onSelect = vi.fn();
  const onClose = vi.fn();
  const { unmount } = render(
    <GraphMap nodes={nodes} selected={selected} onSelect={onSelect} onClose={onClose} />,
  );
  return { region: screen.getByRole("region", { name: "Map" }), onSelect, onClose, unmount };
}

describe("case map", () => {
  it("lists the places of the shown entities, most first", () => {
    const { region } = renderMap();
    expect(region).toHaveTextContent("4 of 5 entities");
    const places = within(within(region).getByRole("list", { name: "Places" })).getAllByRole(
      "button",
    );
    expect(places.map((place) => place.getAttribute("aria-label"))).toEqual([
      "Germany: 1 ASN, 1 netblock",
      "United Kingdom: 1 organization",
      "Office: location at 23.78, 90.41",
    ]);
  });

  it("selects a country's entities, and clears them when chosen again", async () => {
    const first = renderMap();
    await userEvent.click(within(first.region).getByRole("button", { name: /^Germany/ }));
    expect(first.onSelect).toHaveBeenLastCalledWith(["192.0.2.0/24", "AS64496"]);
    first.unmount();

    const again = renderMap(new Set(["192.0.2.0/24", "AS64496"]));
    const germany = within(again.region).getByRole("button", { name: /^Germany/ });
    expect(germany).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(germany);
    expect(again.onSelect).toHaveBeenLastCalledWith([]);
  });

  it("selects a location from its point", async () => {
    const { region, onSelect } = renderMap();
    await userEvent.click(within(region).getByRole("button", { name: /^Office/ }));
    expect(onSelect).toHaveBeenLastCalledWith(["Office"]);
  });

  it("frames the places, and shows the whole world on request", async () => {
    const { region } = renderMap();
    const svg = region.querySelector("svg");
    const fitted = svg?.getAttribute("viewBox");
    expect(fitted).not.toBe("0 0 1000 487");
    await userEvent.click(within(region).getByRole("button", { name: "Whole world" }));
    expect(svg?.getAttribute("viewBox")).toBe("0 0 1000 487");
    await userEvent.click(within(region).getByRole("button", { name: "Fit to places" }));
    expect(svg?.getAttribute("viewBox")).toBe(fitted);
  });

  it("says where places come from when nothing has one", async () => {
    const { region, onClose } = renderMap(new Set(), [node("example.org", "domain")]);
    expect(region).toHaveTextContent("None of the 1 shown entity has a country or coordinates");
    expect(within(region).queryByRole("list")).toBeNull();
    expect(within(region).queryByRole("button", { name: "Whole world" })).toBeNull();
    await userEvent.click(within(region).getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalled();
  });
});
