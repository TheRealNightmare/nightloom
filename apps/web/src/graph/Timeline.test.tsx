/** The timeline strip: bars, choosing a time range with the pointer or the keyboard. */
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import type { EntityNode } from "../domain/entities";
import type { SeenFilter } from "./filters";
import { Timeline } from "./Timeline";

function node(id: string, first: string, last = first): EntityNode {
  return {
    id,
    type: "domain",
    label: id,
    confidence: 0.9,
    source: "manual",
    first_seen: first,
    last_seen: last,
  };
}

const NODES = [
  node("example.org", "2026-11-20T09:00:00Z"),
  node("example.com", "2026-11-20T18:00:00Z"),
  node("example.net", "2026-11-23T10:00:00Z", "2026-11-25T10:00:00Z"),
];
const NOW = Date.parse("2026-11-30T12:00:00Z");

function renderTimeline(seen: SeenFilter = { kind: "all" }, selected: EntityNode | null = null) {
  const onSeenChange = vi.fn<(seen: SeenFilter) => void>();
  const onClose = vi.fn<() => void>();
  const view = render(
    <Timeline
      nodes={NODES}
      seen={seen}
      now={NOW}
      selected={selected}
      onSeenChange={onSeenChange}
      onClose={onClose}
    />,
  );
  const bars = screen.getByRole("toolbar", { name: "Timeline bars" });
  return { ...view, bars, onSeenChange, onClose };
}

describe("Timeline", () => {
  it("draws one bar per day with what was first seen in it", () => {
    const { bars } = renderTimeline();
    expect(screen.getByRole("region", { name: "Timeline" })).toBeVisible();
    expect(screen.getByText(/Entities by first seen, per day/)).toBeVisible();
    const buttons = within(bars).getAllByRole("button");
    expect(buttons.map((button) => button.getAttribute("aria-label"))).toEqual([
      "20 Nov 2026: 2 entities first seen",
      "21 Nov 2026: 0 entities first seen",
      "22 Nov 2026: 0 entities first seen",
      "23 Nov 2026: 1 entity first seen",
      "24 Nov 2026: 0 entities first seen",
      "25 Nov 2026: 0 entities first seen",
    ]);
    // Nothing is chosen while the time filter is off.
    for (const button of buttons) expect(button).toHaveAttribute("aria-pressed", "false");
  });

  it("chooses a bar with a click, and a range by dragging across bars", async () => {
    const user = userEvent.setup();
    const { bars, onSeenChange } = renderTimeline();
    await user.click(within(bars).getByRole("button", { name: /^23 Nov/ }));
    expect(onSeenChange).toHaveBeenCalledTimes(1);
    expect(onSeenChange).toHaveBeenLastCalledWith({
      kind: "range",
      from: "2026-11-23",
      to: "2026-11-23",
    });
    await user.pointer([
      { keys: "[MouseLeft>]", target: within(bars).getByRole("button", { name: /^21 Nov/ }) },
      { target: within(bars).getByRole("button", { name: /^24 Nov/ }) },
      { keys: "[/MouseLeft]" },
    ]);
    expect(onSeenChange).toHaveBeenLastCalledWith({
      kind: "range",
      from: "2026-11-21",
      to: "2026-11-24",
    });
  });

  it("moves between bars with the arrow keys and chooses with Enter, Shift extending", async () => {
    const user = userEvent.setup();
    const { bars, onSeenChange } = renderTimeline();
    // After Close, one tab stop for all the bars: the last one.
    await user.tab();
    await user.tab();
    expect(within(bars).getByRole("button", { name: /^25 Nov/ })).toHaveFocus();
    await user.keyboard("{Home}");
    expect(within(bars).getByRole("button", { name: /^20 Nov/ })).toHaveFocus();
    await user.keyboard("{ArrowRight}{Enter}");
    expect(onSeenChange).toHaveBeenLastCalledWith({
      kind: "range",
      from: "2026-11-21",
      to: "2026-11-21",
    });
    await user.keyboard("{ArrowRight}{ArrowRight}{Shift>}{Enter}{/Shift}");
    expect(onSeenChange).toHaveBeenLastCalledWith({
      kind: "range",
      from: "2026-11-21",
      to: "2026-11-23",
    });
    await user.keyboard("{End}");
    expect(within(bars).getByRole("button", { name: /^25 Nov/ })).toHaveFocus();
    expect(onSeenChange).toHaveBeenCalledTimes(2);
  });

  it("marks the bars the time filter covers and clears it", async () => {
    const user = userEvent.setup();
    const { bars, onSeenChange } = renderTimeline({
      kind: "range",
      from: "2026-11-22",
      to: "2026-11-23",
    });
    const pressed = within(bars)
      .getAllByRole("button")
      .filter((button) => button.getAttribute("aria-pressed") === "true");
    expect(pressed.map((button) => button.getAttribute("aria-label")?.slice(0, 6))).toEqual([
      "22 Nov",
      "23 Nov",
    ]);
    await user.click(screen.getByRole("button", { name: "Show all times" }));
    expect(onSeenChange).toHaveBeenLastCalledWith({ kind: "all" });
  });

  it("shows when the selected entity was seen", () => {
    const selected = NODES[2] ?? null;
    renderTimeline({ kind: "all" }, selected);
    expect(
      screen.getByRole("img", { name: "example.net: seen from 2026-11-23 to 2026-11-25" }),
    ).toBeInTheDocument();
  });

  it("says when there is nothing to draw, and closes", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn<() => void>();
    render(
      <Timeline
        nodes={[]}
        seen={{ kind: "all" }}
        now={NOW}
        selected={null}
        onSeenChange={vi.fn()}
        onClose={onClose}
      />,
    );
    expect(screen.getByText("No dates to show.")).toBeVisible();
    expect(screen.queryByRole("toolbar")).toBeNull();
    await user.click(screen.getByRole("button", { name: "Close" }));
    expect(onClose).toHaveBeenCalled();
  });
});
