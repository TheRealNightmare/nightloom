import { describe, expect, it } from "vitest";

import type { Finding } from "../../api/extractions";
import { addedText, foundText, noteFor, personSkippedText } from "./extractText";

const base: Finding = {
  type: "domain",
  value: "example.org",
  key: "domain:example.org",
  written: "example.org",
  context: "See example.org.",
  source: "rules",
  english: null,
};

describe("extraction texts", () => {
  it("counts what was found by type, keeping acronyms", () => {
    const of = (type: Finding["type"]) => ({ ...base, type });
    expect(foundText([])).toBe("Nothing that could be an entity was found in this text.");
    expect(foundText([of("domain"), of("domain"), of("url"), of("ip_address")])).toBe(
      "Found 4: 2 domains, 1 URL and 1 IP address.",
    );
    expect(foundText([of("organization")])).toBe("Found 1: 1 organization.");
  });

  it("notes where an entity came from, within the API's limit", () => {
    expect(noteFor(base)).toBe("Found in pasted text: “See example.org.”");
    expect(noteFor({ ...base, english: "Example" })).toBe(
      "Found in pasted text (in English: Example): “See example.org.”",
    );
    const long = noteFor({ ...base, context: "x".repeat(600) });
    expect(long).toHaveLength(500);
    expect(long.endsWith("…”")).toBe(true);
  });

  it("reports what was added and left out", () => {
    expect(addedText(2, 1, 0)).toBe("Added 3 entities from the text; 1 was already in the case.");
    expect(addedText(1, 0, 2)).toBe("Added 1 entity from the text; 2 could not be added.");
    expect(personSkippedText(0)).toBeNull();
    expect(personSkippedText(1)).toBe(
      "1 person-related value was left out (email addresses, names): this case does not allow person entities.",
    );
  });
});
