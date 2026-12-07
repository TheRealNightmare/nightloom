import { describe, expect, it } from "vitest";

import { MAP_HEIGHT, MAP_WIDTH, project } from "./projection";
import { fitBox, WORLD_BOX } from "./view";

describe("Equal Earth projection", () => {
  it("puts the origin in the middle and keeps the world in the map", () => {
    expect(project(0, 0)).toEqual([MAP_WIDTH / 2, MAP_HEIGHT / 2]);
    const [west] = project(-180, 0);
    const [east] = project(180, 0);
    expect(west).toBeCloseTo(0);
    expect(east).toBeCloseTo(MAP_WIDTH);
    // The height is rounded to a whole unit.
    expect(project(0, 90)[1]).toBeCloseTo(0, 0);
    expect(project(0, -90)[1]).toBeCloseTo(MAP_HEIGHT, 0);
    expect(MAP_HEIGHT).toBe(487);
  });

  it("is symmetric and puts north up", () => {
    const [x, y] = project(90.4, 23.8);
    const [mx, my] = project(-90.4, -23.8);
    expect(x - MAP_WIDTH / 2).toBeCloseTo(MAP_WIDTH / 2 - mx);
    expect(y).toBeLessThan(MAP_HEIGHT / 2);
    expect(my - MAP_HEIGHT / 2).toBeCloseTo(MAP_HEIGHT / 2 - y);
  });
});

describe("fitting the map", () => {
  it("shows the world when there is nothing to frame", () => {
    expect(fitBox([])).toBe(WORLD_BOX);
  });

  it("frames one place with room around it, inside the world", () => {
    const [x, y, width, height] = fitBox([[500, 100]]);
    expect(width).toBeGreaterThanOrEqual(180);
    expect(width / height).toBeCloseTo(2.4);
    expect(x).toBeLessThan(500);
    expect(x + width).toBeGreaterThan(500);
    expect(y).toBeGreaterThanOrEqual(0);
    expect(y).toBeLessThan(100);
  });

  it("keeps a frame at the edge inside the map", () => {
    const [x, y] = fitBox([[5, 5]]);
    expect(x).toBe(0);
    expect(y).toBe(0);
  });

  it("shows the world when places are spread across it", () => {
    expect(
      fitBox([
        [20, 100],
        [980, 400],
      ]),
    ).toBe(WORLD_BOX);
  });
});
