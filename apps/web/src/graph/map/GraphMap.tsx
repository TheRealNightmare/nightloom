import { useId, useMemo, useState } from "react";

import { ENTITY_TYPE_INFO, type EntityNode } from "../../domain/entities";
import { countryName, describeNodes, placesOf } from "./places";
import { project } from "./projection";
import { fitBox, WORLD_BOX, type Box } from "./view";
import world from "./world.json";

interface WorldCountry {
  code: string;
  name: string;
  path: string;
  label: [number, number];
}

const WORLD = world as { width: number; height: number; land: string; countries: WorldCountry[] };
const OUTLINES = new Map(WORLD.countries.map((country) => [country.code, country]));
const NAMES = new Map(WORLD.countries.map((country) => [country.code, country.name]));

export interface GraphMapProps {
  /** The entities the graph shows (every filter, the time included, applied). */
  nodes: readonly EntityNode[];
  /** The selected entities. */
  selected: ReadonlySet<string>;
  /** Selects these entities in the graph (none: clears the selection). */
  onSelect: (ids: readonly string[]) => void;
  onClose: () => void;
}

const plural = (count: number, one: string, many: string) =>
  `${count.toLocaleString("en")} ${count === 1 ? one : many}`;

/**
 * The case map, under the graph: the countries the shown entities are
 * registered in, shaded by how many, and Location entities as points. It
 * draws what the graph shows, so the timeline and the filters narrow it too;
 * choosing a country (on the map or in the list) selects its entities in
 * the graph, and the selection is outlined here. The outlines are bundled
 * (Natural Earth), so nothing about a case leaves the instance.
 */
export default function GraphMap({ nodes, selected, onSelect, onClose }: GraphMapProps) {
  const id = useId();
  const places = useMemo(() => placesOf(nodes), [nodes]);
  const [whole, setWhole] = useState(false);

  const points = useMemo(
    () =>
      places.points.map((point) => ({
        ...point,
        at: project(point.longitude, point.latitude),
      })),
    [places],
  );
  const fitted = useMemo<Box>(() => {
    const anchors: (readonly [number, number])[] = [];
    for (const country of places.countries) {
      const outline = OUTLINES.get(country.code);
      if (outline) anchors.push(outline.label);
    }
    for (const point of points) anchors.push(point.at);
    return fitBox(anchors);
  }, [places, points]);
  const box = whole ? WORLD_BOX : fitted;
  const fits = fitted !== WORLD_BOX;
  // Sizes that stay about the same on screen whatever part of the world is shown.
  const unit = box[2] / 400;
  const peak = Math.max(1, ...places.countries.map((country) => country.nodes.length));
  const byCode = new Map(places.countries.map((country) => [country.code, country]));

  const placed = nodes.length - places.unplaced;
  const anySelected = (list: readonly EntityNode[]) => list.some((node) => selected.has(node.id));
  const allSelected = (list: readonly EntityNode[]) =>
    list.length > 0 && list.every((node) => selected.has(node.id));
  const choose = (list: readonly EntityNode[]) => {
    onSelect(allSelected(list) ? [] : list.map((node) => node.id));
  };

  const caption =
    nodes.length === 0
      ? "Nothing is shown in the graph."
      : placed === 0
        ? `None of the ${plural(nodes.length, "shown entity", "shown entities")} has a country or coordinates. Netblocks and ASNs get a country from RDAP, organizations from GLEIF or Wikidata.`
        : `Where the shown entities are registered (a country) or located: ${placed.toLocaleString("en")} of ${plural(nodes.length, "entity", "entities")}. Choose a place to select them in the graph.`;

  return (
    <section className="map" aria-labelledby={`${id}-title`}>
      <div className="timeline__header">
        <h2 id={`${id}-title`} className="overlay-title">
          Map
        </h2>
        <p className="timeline__caption">{caption}</p>
        {fits && (
          <button
            type="button"
            className="link-button"
            onClick={() => {
              setWhole((current) => !current);
            }}
          >
            {whole ? "Fit to places" : "Whole world"}
          </button>
        )}
        <button type="button" className="link-button" onClick={onClose}>
          Close
        </button>
      </div>
      <div className="map__body">
        <svg
          className="map__svg"
          viewBox={box.join(" ")}
          preserveAspectRatio="xMidYMid meet"
          aria-hidden="true"
          focusable="false"
        >
          <path className="map__land" d={WORLD.land} />
          {WORLD.countries.map((outline) => {
            const country = byCode.get(outline.code);
            if (!country) return <path key={outline.code} className="map__land" d={outline.path} />;
            return (
              <path
                key={outline.code}
                className={`map__country${anySelected(country.nodes) ? " map__country--selected" : ""}`}
                d={outline.path}
                fillOpacity={0.25 + 0.6 * Math.sqrt(country.nodes.length / peak)}
                onClick={() => {
                  choose(country.nodes);
                }}
              >
                <title>{`${outline.name}: ${describeNodes(country.nodes)}`}</title>
              </path>
            );
          })}
          {places.countries.map((country) => {
            const outline = OUTLINES.get(country.code);
            if (!outline) return null;
            return (
              <circle
                key={country.code}
                className={`map__count${anySelected(country.nodes) ? " map__count--selected" : ""}`}
                cx={outline.label[0]}
                cy={outline.label[1]}
                r={unit * (2 + 4 * Math.sqrt(country.nodes.length / peak))}
                onClick={() => {
                  choose(country.nodes);
                }}
              >
                <title>{`${outline.name}: ${describeNodes(country.nodes)}`}</title>
              </circle>
            );
          })}
          {points.map((point) => (
            <circle
              key={point.node.id}
              className={`map__point${selected.has(point.node.id) ? " map__point--selected" : ""}`}
              cx={point.at[0]}
              cy={point.at[1]}
              r={unit * 2.5}
              onClick={() => {
                choose([point.node]);
              }}
            >
              <title>{point.node.label}</title>
            </circle>
          ))}
        </svg>
        {placed > 0 && (
          <ul className="map__list" aria-label="Places">
            {places.countries.map((country) => {
              const name = countryName(country.code, NAMES);
              const what = describeNodes(country.nodes);
              return (
                <li key={country.code}>
                  <button
                    type="button"
                    className="map__place"
                    aria-pressed={allSelected(country.nodes)}
                    aria-label={`${name}: ${what}`}
                    title={OUTLINES.has(country.code) ? what : `${what} (not drawn on the map)`}
                    onClick={() => {
                      choose(country.nodes);
                    }}
                  >
                    <span className="map__place-name">{name}</span>
                    <span className="map__place-count">
                      {country.nodes.length.toLocaleString("en")}
                    </span>
                  </button>
                </li>
              );
            })}
            {points.map((point) => (
              <li key={point.node.id}>
                <button
                  type="button"
                  className="map__place"
                  aria-pressed={selected.has(point.node.id)}
                  aria-label={`${point.node.label}: ${ENTITY_TYPE_INFO[point.node.type].label.toLowerCase()} at ${point.latitude.toFixed(2)}, ${point.longitude.toFixed(2)}`}
                  onClick={() => {
                    choose([point.node]);
                  }}
                >
                  <span className="map__place-name">{point.node.label}</span>
                  <span className="map__place-count">●</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </div>
    </section>
  );
}
