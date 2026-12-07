/**
 * The Equal Earth projection (Šavrič, Patterson and Jenny, 2018): an
 * equal-area world map, so a country's size on it matches its size on Earth.
 * Plain arithmetic, shared by the map's own pins and by
 * `scripts/world-map.mjs`, which projects the country outlines ahead of time.
 */

const A1 = 1.340264;
const A2 = -0.081106;
const A3 = 0.000893;
const A4 = 0.003796;
const M = Math.sqrt(3) / 2;
/** Half the projection's width and height in its own units (λ = ±π; φ = ±π/2). */
const X_MAX = Math.PI / (M * A1);
const Y_MAX = raw(0, Math.PI / 2)[1];

/** The map's size in SVG units. */
export const MAP_WIDTH = 1000;
export const MAP_HEIGHT = Math.round((MAP_WIDTH * Y_MAX) / X_MAX);

function raw(lambda: number, phi: number): [number, number] {
  const l = Math.asin(M * Math.sin(phi));
  const l2 = l * l;
  const l6 = l2 * l2 * l2;
  return [
    (lambda * Math.cos(l)) / (M * (A1 + 3 * A2 * l2 + l6 * (7 * A3 + 9 * A4 * l2))),
    l * (A1 + A2 * l2 + l6 * (A3 + A4 * l2)),
  ];
}

/** Longitude and latitude in degrees → SVG x (east) and y (south), 0 to MAP_WIDTH / MAP_HEIGHT. */
export function project(longitude: number, latitude: number): [number, number] {
  const [x, y] = raw((longitude * Math.PI) / 180, (latitude * Math.PI) / 180);
  const scale = MAP_WIDTH / (2 * X_MAX);
  return [MAP_WIDTH / 2 + x * scale, MAP_HEIGHT / 2 - y * scale];
}
