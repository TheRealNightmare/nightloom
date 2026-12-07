/** The map under the graph: opening it, following the filters, and selecting from it. */
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { sampleGraph } from "../demo/sampleGraph";
import type { InvestigationGraph } from "../domain/entities";
import { FakeSigma, waitForSigma } from "../test/sigmaMock";
import { ThemeProvider } from "../theme/ThemeProvider";
import { GraphView } from "./GraphView";
import { MAP_STORAGE_KEY } from "./preferences";

vi.mock("sigma", () => import("../test/sigmaMock"));

const COUNTRIES: Record<string, string> = {
  "net:192.0.2.0/24": "DE",
  "net:198.51.100.0/24": "DE",
  "net:203.0.113.0/24": "NL",
  "asn:64496": "DE",
};

const data: InvestigationGraph = {
  nodes: sampleGraph.nodes.map((node) => {
    const country = COUNTRIES[node.id];
    return country ? { ...node, properties: { ...node.properties, country } } : node;
  }),
  edges: sampleGraph.edges,
};

async function renderGraph() {
  render(
    <ThemeProvider>
      <GraphView data={data} overview={() => <p>Overview</p>} />
    </ThemeProvider>,
  );
  return waitForSigma();
}

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(() => {
  FakeSigma.reset();
  window.localStorage.clear();
});

describe("graph map", () => {
  it("is closed by default and remembers being opened", async () => {
    await renderGraph();
    const toggle = screen.getByRole("button", { name: "Map" });
    expect(toggle).toHaveAttribute("aria-pressed", "false");
    await userEvent.click(toggle);
    const region = await screen.findByRole("region", { name: "Map" });
    expect(window.localStorage.getItem(MAP_STORAGE_KEY)).toBe("on");
    await userEvent.click(within(region).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("region", { name: "Map" })).toBeNull();
    expect(window.localStorage.getItem(MAP_STORAGE_KEY)).toBe("off");
  });

  it("selects a country's entities in the graph", async () => {
    window.localStorage.setItem(MAP_STORAGE_KEY, "on");
    await renderGraph();
    const region = await screen.findByRole("region", { name: "Map" });
    await userEvent.click(within(region).getByRole("button", { name: /^Germany/ }));
    expect(await screen.findByText("3 entities selected")).toBeVisible();
    expect(within(region).getByRole("button", { name: /^Germany/ })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    await userEvent.click(within(region).getByRole("button", { name: /^Netherlands/ }));
    expect(await screen.findByRole("heading", { name: "203.0.113.0/24" })).toBeVisible();
  });

  it("shows only what the graph shows", async () => {
    window.localStorage.setItem(MAP_STORAGE_KEY, "on");
    await renderGraph();
    const region = await screen.findByRole("region", { name: "Map" });
    expect(within(region).getByRole("button", { name: /^Germany/ })).toHaveAccessibleName(
      "Germany: 2 netblocks, 1 ASN",
    );
    await userEvent.click(screen.getByRole("button", { name: /^Netblock/ }));
    await waitFor(() => {
      expect(within(region).getByRole("button", { name: /^Germany/ })).toHaveAccessibleName(
        "Germany: 1 ASN",
      );
    });
    expect(within(region).queryByRole("button", { name: /^Netherlands/ })).toBeNull();
  });
});
