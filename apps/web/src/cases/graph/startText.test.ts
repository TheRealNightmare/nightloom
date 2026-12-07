import { describe, expect, it } from "vitest";

import { EXPOSURE_PROFILE, QUICK_PROFILE, makeProfile } from "../../test/caseFixtures";
import { detectKind, lookupProfile, sourcesText } from "./startText";

describe("detectKind", () => {
  it.each([
    ["example.org", "domain"],
    ["  www.Example.ORG. ", "domain"],
    ["192.0.2.10", "ip_address"],
    ["2001:db8::10", "ip_address"],
    ["ada@example.org", "email"],
    ["Example Ltd", "organization"],
    ["Acme", "organization"],
  ] as const)("%s is a %s", (value, kind) => {
    expect(detectKind(value)).toBe(kind);
  });
});

describe("lookupProfile", () => {
  const ipProfile = makeProfile({
    id: "ip-network-context",
    name: "IP / network context",
    shuttles: ["reverse-dns", "ripestat", "rdap", "internetdb"],
    input_types: ["ip_address", "netblock", "asn"],
  });

  it("picks the built-in profile for the type", () => {
    const profiles = [QUICK_PROFILE, EXPOSURE_PROFILE, ipProfile];
    expect(lookupProfile("domain", profiles)).toBe(QUICK_PROFILE);
    expect(lookupProfile("ip_address", profiles)).toBe(ipProfile);
    expect(lookupProfile("organization", profiles)).toBeNull();
  });

  it("offers nothing when that profile is missing or does not take the type", () => {
    expect(lookupProfile("ip_address", [QUICK_PROFILE])).toBeNull();
    expect(lookupProfile("domain", [makeProfile({ input_types: ["ip_address"] })])).toBeNull();
  });

  it("counts the sources that are installed", () => {
    expect(sourcesText(QUICK_PROFILE)).toBe("3 public sources");
    expect(sourcesText(makeProfile({ missing_shuttles: ["rdap", "dns"] }))).toBe("1 public source");
  });
});
