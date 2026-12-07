/** Which part of the world the case map shows. */
import { MAP_HEIGHT, MAP_WIDTH } from "./projection";

/** x, y, width, height in map units (an SVG viewBox). */
export type Box = readonly [number, number, number, number];

export const WORLD_BOX: Box = [0, 0, MAP_WIDTH, MAP_HEIGHT];
/** The smallest area shown around places, so one country is seen with its neighbours. */
const MIN_WIDTH = 180;
const PADDING = 30;
/** Width to height of a fitted view; the strip is wide. */
const ASPECT = 2.4;

/**
 * The view that frames `points` (projected) with some room around them, at
 * least MIN_WIDTH wide, kept inside the world; the whole world when there
 * are none.
 */
export function fitBox(points: readonly (readonly [number, number])[]): Box {
  if (points.length === 0) return WORLD_BOX;
  const xs = points.map(([x]) => x);
  const ys = points.map(([, y]) => y);
  const x0 = Math.min(...xs);
  const x1 = Math.max(...xs);
  const y0 = Math.min(...ys);
  const y1 = Math.max(...ys);
  let width = Math.max(x1 - x0 + 2 * PADDING, MIN_WIDTH);
  let height = y1 - y0 + 2 * PADDING;
  if (width / height > ASPECT) height = width / ASPECT;
  else width = height * ASPECT;
  if (width >= MAP_WIDTH || height >= MAP_HEIGHT) return WORLD_BOX;
  const x = Math.min(Math.max((x0 + x1) / 2 - width / 2, 0), MAP_WIDTH - width);
  const y = Math.min(Math.max((y0 + y1) / 2 - height / 2, 0), MAP_HEIGHT - height);
  return [x, y, width, height];
}
