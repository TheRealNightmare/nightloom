/** The timeline under the graph: opening it, and choosing a time filtering the graph. */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DemoPage } from "../demo/DemoPage";
import { FakeSigma, waitForSigma } from "../test/sigmaMock";
import { ThemeProvider } from "../theme/ThemeProvider";
import type { NightloomGraph } from "./buildGraph";
import { TIMELINE_STORAGE_KEY } from "./preferences";

vi.mock("sigma", () => import("../test/sigmaMock"));

async function renderDemo() {
  render(
    <ThemeProvider>
      <DemoPage />
    </ThemeProvider>,
  );
  const sigma = await waitForSigma();
  return { sigma, graph: sigma.graph as unknown as NightloomGraph };
}

beforeEach(() => {
  window.localStorage.clear();
});

afterEach(() => {
  FakeSigma.reset();
  window.localStorage.clear();
});

describe("graph timeline", () => {
  it("is closed by default and remembers being opened", async () => {
    await renderDemo();
    const toggle = screen.getByRole("button", { name: "Timeline" });
    expect(toggle).toHaveAttribute("aria-pressed", "false");
    expect(screen.queryByRole("region", { name: "Timeline" })).toBeNull();
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("region", { name: "Timeline" })).toBeVisible();
    expect(window.localStorage.getItem(TIMELINE_STORAGE_KEY)).toBe("on");
    await userEvent.click(
      within(screen.getByRole("region", { name: "Timeline" })).getByRole("button", {
        name: "Close",
      }),
    );
    expect(screen.queryByRole("region", { name: "Timeline" })).toBeNull();
    expect(window.localStorage.getItem(TIMELINE_STORAGE_KEY)).toBe("off");
  });

  it("filters the graph to what was seen in the chosen bars, and shows all times again", async () => {
    window.localStorage.setItem(TIMELINE_STORAGE_KEY, "on");
    const { sigma, graph } = await renderDemo();
    const region = screen.getByRole("region", { name: "Timeline" });
    const bars = within(region).getAllByRole("button", { pressed: false });
    const total = graph.order;
    const hidden = () =>
      graph.filterNodes((node) => sigma.nodeView(node)["visibility"] === "hidden").length;
    expect(hidden()).toBe(0);
    // The first bar: only what was seen by then stays.
    const first = bars.find((bar) => bar.hasAttribute("data-bin"));
    if (!first) throw new Error("no bar");
    await userEvent.click(first);
    expect(first).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByRole("button", { name: /Filters/ })).toHaveTextContent("1");
    expect(hidden()).toBeGreaterThan(0);
    expect(hidden()).toBeLessThan(total);
    await userEvent.click(within(region).getByRole("button", { name: "Show all times" }));
    expect(hidden()).toBe(0);
  });
});
