import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent,
  type PointerEvent,
} from "react";

import type { EntityNode } from "../domain/entities";
import type { SeenFilter } from "./filters";
import {
  binDescription,
  binIndexOf,
  binLabel,
  binsInFilter,
  buildTimeline,
  labelEvery,
  rangeOfBins,
} from "./timeline";

export interface TimelineProps {
  /** The entities the other filters show (the time filter itself is left out). */
  nodes: readonly EntityNode[];
  seen: SeenFilter;
  now: number;
  /** The selected entity, drawn as a span from its first to its last sighting. */
  selected: Pick<EntityNode, "label" | "first_seen" | "last_seen"> | null;
  onSeenChange: (seen: SeenFilter) => void;
  onClose: () => void;
}

const STEP_WORDS = { day: "day", week: "week", month: "month", year: "year" } as const;

function barIndex(target: EventTarget | null): number | null {
  if (!(target instanceof Element)) return null;
  const bar = target.closest<HTMLElement>("[data-bin]");
  const index = Number(bar?.dataset["bin"]);
  return bar && Number.isInteger(index) ? index : null;
}

/**
 * The timeline strip under the graph: one bar per day, week, month or year
 * with the number of entities first seen in it. Choosing bars (a click, a
 * drag across them, or Enter; Shift extends from the last choice) sets the
 * "Seen between" filter to their days, which the graph and the Filters panel
 * share. Arrow keys, Home and End move between bars.
 */
export function Timeline({ nodes, seen, now, selected, onSeenChange, onClose }: TimelineProps) {
  const id = useId();
  const timeline = useMemo(() => buildTimeline(nodes), [nodes]);
  const { bins, step, peak } = timeline;
  const chosen = useMemo(() => binsInFilter(bins, seen, now), [bins, seen, now]);
  const [drag, setDrag] = useState<{ from: number; to: number } | null>(null);
  const anchorRef = useRef<number | null>(null);
  const [focusIndex, setFocusIndex] = useState(() => Math.max(0, bins.length - 1));
  const barsRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);

  useEffect(() => {
    const element = barsRef.current;
    if (!element || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(() => {
      setWidth(element.clientWidth);
    });
    observer.observe(element);
    setWidth(element.clientWidth);
    return () => {
      observer.disconnect();
    };
  }, []);

  const every = labelEvery(bins.length, width);
  const current = Math.min(focusIndex, Math.max(0, bins.length - 1));
  const filtered = chosen.some(Boolean);

  const choose = (index: number, extend: boolean) => {
    const anchor = extend && anchorRef.current !== null ? anchorRef.current : index;
    anchorRef.current = anchor;
    onSeenChange(rangeOfBins(bins, anchor, index));
  };

  const focusBar = (index: number) => {
    const next = Math.max(0, Math.min(bins.length - 1, index));
    setFocusIndex(next);
    barsRef.current?.querySelector<HTMLElement>(`[data-bin="${String(next)}"]`)?.focus();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>) => {
    const moves: Record<string, number> = {
      ArrowLeft: current - 1,
      ArrowRight: current + 1,
      Home: 0,
      End: bins.length - 1,
    };
    const target = moves[event.key];
    if (target === undefined) return;
    event.preventDefault();
    focusBar(target);
  };

  const onPointerDown = (event: PointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    const index = barIndex(event.target);
    if (index === null) return;
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      // No capture (an old browser or a test DOM): moves over the bars still work.
    }
    setDrag({ from: index, to: index });
  };

  const onPointerMove = (event: PointerEvent<HTMLDivElement>) => {
    if (drag === null) return;
    // With the pointer captured, the target is the strip: find the bar under it.
    const under =
      typeof document.elementFromPoint === "function"
        ? document.elementFromPoint(event.clientX, event.clientY)
        : null;
    const index = barIndex(under) ?? barIndex(event.target);
    if (index !== null && index !== drag.to) setDrag({ ...drag, to: index });
  };

  const onPointerUp = (event: PointerEvent<HTMLDivElement>) => {
    if (drag === null) return;
    setDrag(null);
    const extend = event.shiftKey && drag.from === drag.to;
    if (extend) choose(drag.to, true);
    else {
      anchorRef.current = drag.from;
      onSeenChange(rangeOfBins(bins, drag.from, drag.to));
    }
  };

  const onBarClick = (event: MouseEvent<HTMLButtonElement>, index: number) => {
    // Pointer clicks were handled on pointer up; this is Enter or Space.
    if (event.detail !== 0) return;
    choose(index, event.shiftKey);
  };

  const span = useMemo(() => {
    if (!selected) return null;
    const first = binIndexOf(bins, Date.parse(selected.first_seen));
    const last =
      binIndexOf(bins, Date.parse(selected.last_seen)) ??
      (bins.length > 0 ? bins.length - 1 : null);
    if (first === null || last === null) return null;
    return { first, last };
  }, [selected, bins]);

  const dragLo = drag === null ? -1 : Math.min(drag.from, drag.to);
  const dragHi = drag === null ? -1 : Math.max(drag.from, drag.to);

  return (
    <section className="timeline" aria-labelledby={`${id}-title`}>
      <div className="timeline__header">
        <h2 id={`${id}-title`} className="overlay-title">
          Timeline
        </h2>
        <p className="timeline__caption" id={`${id}-caption`}>
          {bins.length === 0
            ? "No dates to show."
            : `Entities by first seen, per ${STEP_WORDS[step]}. Choose bars to show only what was seen then.`}
          {timeline.undated > 0 && ` ${timeline.undated.toLocaleString("en")} without a date.`}
        </p>
        {filtered && (
          <button
            type="button"
            className="link-button"
            onClick={() => {
              anchorRef.current = null;
              onSeenChange({ kind: "all" });
            }}
          >
            Show all times
          </button>
        )}
        <button type="button" className="link-button" onClick={onClose}>
          Close
        </button>
      </div>
      {bins.length > 0 && (
        <div className="timeline__plot">
          <div
            ref={barsRef}
            className="timeline__bars"
            role="toolbar"
            aria-label="Timeline bars"
            aria-describedby={`${id}-caption`}
            onKeyDown={onKeyDown}
            onPointerDown={onPointerDown}
            onPointerMove={onPointerMove}
            onPointerUp={onPointerUp}
            onPointerCancel={() => {
              setDrag(null);
            }}
          >
            {bins.map((bin, index) => {
              const inDrag = index >= dragLo && index <= dragHi;
              const on = drag === null ? (chosen[index] ?? false) : inDrag;
              return (
                <button
                  key={bin.start}
                  type="button"
                  data-bin={index}
                  className={on ? "timeline__bar timeline__bar--on" : "timeline__bar"}
                  aria-label={binDescription(bin, step)}
                  aria-pressed={on}
                  tabIndex={index === current ? 0 : -1}
                  onFocus={() => {
                    setFocusIndex(index);
                  }}
                  onClick={(event) => {
                    onBarClick(event, index);
                  }}
                >
                  <span
                    className="timeline__fill"
                    style={{
                      height: `${String(bin.count === 0 ? 0 : Math.max(4, (bin.count / peak) * 100))}%`,
                    }}
                  />
                </button>
              );
            })}
          </div>
          {span !== null && selected !== null && (
            <div
              className="timeline__span"
              role="img"
              aria-label={`${selected.label}: seen from ${selected.first_seen.slice(0, 10)} to ${selected.last_seen.slice(0, 10)}`}
              style={{
                left: `${String((span.first / bins.length) * 100)}%`,
                width: `${String(((span.last - span.first + 1) / bins.length) * 100)}%`,
              }}
            />
          )}
          <div className="timeline__axis" aria-hidden="true">
            {bins.map((bin, index) => (
              <span key={bin.start} className="timeline__tick">
                {/* A label needs `every` bars of room, so none starts too near the end. */}
                {index % every === 0 && (every === 1 || index + every <= bins.length)
                  ? binLabel(bin, step)
                  : ""}
              </span>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
