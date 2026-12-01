import { describe, expect, it } from "vitest";

import { isChangePage } from "../api/changes";
import type { Member } from "../api/cases";
import {
  changeAuthor,
  changeDay,
  changeWindow,
  countsSummary,
  dayHeading,
  describeChange,
  entityChangesPath,
  formatChangeValue,
  keyValue,
  typeLabel,
} from "./changesText";
import { makeChange } from "../test/caseFixtures";

const NOW = Date.parse("2026-11-30T12:00:00Z");

describe("changeWindow", () => {
  it("counts presets back from now and leaves the end open", () => {
    expect(changeWindow("24h", NOW)).toEqual({ since: "2026-11-29T12:00:00.000Z", until: null });
    expect(changeWindow("7d", NOW)).toEqual({ since: "2026-11-23T12:00:00.000Z", until: null });
    expect(changeWindow("30d", NOW).since).toBe("2026-10-31T12:00:00.000Z");
    expect(changeWindow("all", NOW)).toEqual({ since: null, until: null });
  });

  it("takes whole UTC days between dates, the last one included", () => {
    expect(changeWindow("custom", NOW, "2026-11-20", "2026-11-22")).toEqual({
      since: "2026-11-20T00:00:00.000Z",
      until: "2026-11-23T00:00:00.000Z",
    });
    expect(changeWindow("custom", NOW, "", "2026-11-22")).toEqual({
      since: null,
      until: "2026-11-23T00:00:00.000Z",
    });
    expect(changeWindow("custom", NOW, "nope", null)).toEqual({ since: null, until: null });
  });
});

describe("describeChange", () => {
  it("says what was added, linked or changed", () => {
    expect(describeChange(makeChange())).toEqual({
      action: "Added",
      subject: "example.org",
      detail: "Domain",
    });
    expect(
      describeChange(
        makeChange({
          kind: "relationship_added",
          relationship_type: "RESOLVES_TO",
          target_key: "ip_address:192.0.2.1",
          target_type: "ip_address",
        }),
      ),
    ).toEqual({ action: "Linked", subject: "example.org", detail: "resolves to 192.0.2.1" });
    expect(
      describeChange(
        makeChange({
          kind: "property_changed",
          property: "https_status",
          old_value: 200,
          new_value: 503,
        }),
      ),
    ).toEqual({
      action: "https status changed",
      subject: "example.org",
      detail: "from 200 to 503",
    });
    expect(
      describeChange(
        makeChange({ kind: "property_changed", property: "registrar", new_value: "Example" }),
      ),
    ).toEqual({ action: "registrar set", subject: "example.org", detail: "to Example" });
  });

  it("writes values readably and keeps them short", () => {
    expect(formatChangeValue(["a.example.net", "b.example.net"])).toBe(
      "a.example.net, b.example.net",
    );
    expect(formatChangeValue([])).toBe("none");
    expect(formatChangeValue(null)).toBe("none");
    expect(formatChangeValue(true)).toBe("true");
    expect(formatChangeValue({ a: 1 })).toBe('{"a":1}');
    const long = formatChangeValue("x".repeat(300));
    expect(long).toHaveLength(120);
    expect(long.endsWith("…")).toBe(true);
  });
});

describe("small helpers", () => {
  it("names keys, types, days and authors", () => {
    expect(keyValue("username:github:someone")).toBe("github:someone");
    expect(keyValue("odd")).toBe("odd");
    expect(typeLabel("ip_address")).toBe("IP address");
    expect(typeLabel("future_type")).toBe("future type");
    expect(changeDay("2026-11-30T23:59:59Z")).toBe("2026-11-30");
    expect(dayHeading("2026-11-03")).toBe("3 November 2026");
    const ada = { user_id: "u1", display_name: "Ada Analyst", email: "ada@example.org" } as Member;
    expect(changeAuthor(makeChange(), [ada])).toBe("dns");
    expect(changeAuthor(makeChange({ source: "manual", actor_id: "u1" }), [ada])).toBe(
      "Ada Analyst",
    );
    expect(changeAuthor(makeChange({ source: "manual", actor_id: "u2" }), [ada])).toBe("someone");
    expect(entityChangesPath("c1", "domain:example.org")).toBe(
      "/cases/c1/changes?entity=domain%3Aexample.org",
    );
  });

  it("sums up a window's counts", () => {
    expect(countsSummary({ entity_added: 1, relationship_added: 0, property_changed: 1200 })).toBe(
      "1 entity added · 0 relationships added · 1,200 properties changed",
    );
  });

  it("accepts only well-formed pages", () => {
    const counts = { entity_added: 1, relationship_added: 0, property_changed: 0 };
    expect(isChangePage({ items: [makeChange()], next_cursor: null, counts })).toBe(true);
    expect(
      isChangePage({
        items: [{ ...makeChange(), kind: "entity_removed" }],
        next_cursor: null,
        counts,
      }),
    ).toBe(false);
    expect(isChangePage({ items: [], next_cursor: null, counts: {} })).toBe(false);
  });
});
