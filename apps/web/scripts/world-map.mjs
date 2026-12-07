// Builds src/graph/map/world.json, the outlines the case map draws, from
// Natural Earth's 1:50m countries (public domain; https://www.naturalearthdata.com).
//
//   curl -LO https://raw.githubusercontent.com/nvkelso/natural-earth-vector/<commit>/geojson/ne_50m_admin_0_countries.geojson
//   node scripts/world-map.mjs ne_50m_admin_0_countries.geojson
//
// world.json was built from commit ca96624a56bd078437bca8184e78163e5039ad19.
// Each country: its ISO 3166-1 alpha-2 code (ISO_A2_EH; parts without one,
// such as Somaliland, are drawn as land with no code), its name, an SVG path
// projected with Equal Earth (src/graph/map/projection.ts), simplified
// (Douglas–Peucker, tolerance 0.6 map units of 1000) rounded to 0.1 and written as relative moves, and
// and the point where its count is drawn (Natural Earth's LABEL_X / LABEL_Y).
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { MAP_HEIGHT, MAP_WIDTH, project } from "../src/graph/map/projection.ts";

const TOLERANCE = 0.6;
/** Rings smaller than this (square map units) are dropped, except a country's largest. */
const MIN_AREA = 1;

function simplify(points) {
  if (points.length <= 4) return points;
  const keep = new Uint8Array(points.length);
  keep[0] = 1;
  keep[points.length - 1] = 1;
  const stack = [[0, points.length - 1]];
  while (stack.length > 0) {
    const [first, last] = stack.pop();
    const [ax, ay] = points[first];
    const [bx, by] = points[last];
    const dx = bx - ax;
    const dy = by - ay;
    const length = Math.hypot(dx, dy);
    let worst = -1;
    let at = -1;
    for (let i = first + 1; i < last; i += 1) {
      const [px, py] = points[i];
      const distance =
        length === 0
          ? Math.hypot(px - ax, py - ay)
          : Math.abs(dy * px - dx * py + bx * ay - by * ax) / length;
      if (distance > worst) {
        worst = distance;
        at = i;
      }
    }
    if (worst > TOLERANCE) {
      keep[at] = 1;
      stack.push([first, at], [at, last]);
    }
  }
  return points.filter((_, i) => keep[i] === 1);
}

function area(points) {
  let sum = 0;
  for (let i = 0; i < points.length; i += 1) {
    const [x1, y1] = points[i];
    const [x2, y2] = points[(i + 1) % points.length];
    sum += x1 * y2 - x2 * y1;
  }
  return Math.abs(sum) / 2;
}

const round = (value) => Math.round(value * 10) / 10;

/** A ring as an SVG path in whole tenths, relative after the first point (shorter). */
function ringPath(points) {
  const tenths = points.map(([x, y]) => [Math.round(x * 10), Math.round(y * 10)]);
  const [first, ...rest] = tenths;
  let path = `M${String(first[0] / 10)} ${String(first[1] / 10)}l`;
  let [px, py] = first;
  const steps = [];
  for (const [x, y] of rest) {
    if (x === px && y === py) continue;
    steps.push(`${String((x - px) / 10)} ${String((y - py) / 10)}`);
    [px, py] = [x, y];
  }
  path += steps.join(" ").replaceAll(" -", "-");
  return `${path}z`;
}

const source = process.argv[2];
if (!source) {
  console.error("Usage: node scripts/world-map.mjs <ne_50m_admin_0_countries.geojson>");
  process.exit(2);
}
const features = JSON.parse(readFileSync(source, "utf8")).features;
const byCode = new Map();
const land = [];
for (const feature of features) {
  const properties = feature.properties;
  const code = properties.ISO_A2_EH === "-99" ? null : properties.ISO_A2_EH;
  const polygons =
    feature.geometry.type === "Polygon"
      ? [feature.geometry.coordinates]
      : feature.geometry.coordinates;
  const rings = polygons
    .flatMap((polygon) => polygon)
    .map((ring) => simplify(ring.map(([lon, lat]) => project(lon, lat))))
    .filter((ring) => ring.length >= 3);
  const largest = Math.max(0, ...rings.map(area));
  const kept = rings.filter((ring) => area(ring) >= MIN_AREA || area(ring) === largest);
  const path = kept.map(ringPath).join("");

  if (code === null) {
    land.push(path);
    continue;
  }
  const existing = byCode.get(code);
  if (existing) {
    existing.path += path;
    continue;
  }
  const [x, y] = project(properties.LABEL_X, properties.LABEL_Y);
  byCode.set(code, { code, name: properties.NAME, path, label: [round(x), round(y)] });
}
const countries = [...byCode.values()].sort((a, b) => a.code.localeCompare(b.code));
const out = fileURLToPath(new URL("../src/graph/map/world.json", import.meta.url));
writeFileSync(
  out,
  `${JSON.stringify({ width: MAP_WIDTH, height: MAP_HEIGHT, land: land.join(""), countries })}\n`,
);
console.log(`${String(countries.length)} countries, ${String(readFileSync(out).length)} bytes`);
