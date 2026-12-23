import { describe, expect, it } from "vitest";

import {
  bytesOf,
  clip,
  normalizeServer,
  originPattern,
  pageOf,
  screenshotName,
  ServerError,
} from "./page.js";

describe("pageOf", () => {
  it("offers the domain and the address without its query string", () => {
    const page = pageOf("https://user:pw@Login.Example.org/a/b?session=secret#top", " Sign in ");
    expect(page).toEqual({
      url: "https://login.example.org/a/b",
      title: "Sign in",
      host: "login.example.org",
      targets: [
        { type: "domain", value: "login.example.org", label: "Domain login.example.org" },
        {
          type: "url",
          value: "https://login.example.org/a/b",
          label: "Page address https://login.example.org/a/b",
        },
      ],
    });
  });

  it("offers an IP address instead of a domain", () => {
    expect(pageOf("http://192.0.2.10:8080/")?.targets.map((t) => t.type)).toEqual([
      "ip_address",
      "url",
    ]);
    expect(pageOf("http://[2001:db8::1]/")?.targets[0]).toEqual({
      type: "ip_address",
      value: "2001:db8::1",
      label: "IP address 2001:db8::1",
    });
    expect(pageOf("http://intranet/")?.targets.map((t) => t.type)).toEqual(["url"]);
  });

  it("sends only web pages", () => {
    for (const address of ["chrome://extensions", "about:blank", "file:///etc/hosts", "nope"]) {
      expect(pageOf(address)).toBeNull();
    }
    expect(pageOf(undefined)).toBeNull();
  });
});

describe("normalizeServer", () => {
  it("keeps the origin and insists on https", () => {
    expect(normalizeServer(" nightloom.example.org/cases ")).toBe("https://nightloom.example.org");
    expect(normalizeServer("https://n.example.org:8443/x")).toBe("https://n.example.org:8443");
    expect(normalizeServer("http://localhost:5173")).toBe("http://localhost:5173");
    expect(normalizeServer("http://127.0.0.1:8080/")).toBe("http://127.0.0.1:8080");
    expect(() => normalizeServer("http://nightloom.example.org")).toThrow(ServerError);
    expect(() => normalizeServer("")).toThrow("Enter your Nightloom server's address.");
    expect(() => normalizeServer("https://exa mple")).toThrow("That is not a web address.");
    expect(originPattern("https://n.example.org")).toBe("https://n.example.org/*");
  });
});

describe("helpers", () => {
  it("names screenshots by host and time", () => {
    const page = pageOf("https://example.org/")!;
    expect(screenshotName(page, new Date(2026, 11, 23, 9, 5, 7))).toBe(
      "screenshot-example.org-2026-12-23-090507.png",
    );
  });

  it("clips long text", () => {
    expect(clip("abcdef", 10)).toBe("abcdef");
    expect(clip("abcdef", 4)).toBe("abc…");
  });

  it("reads a data URL's bytes", () => {
    expect([...bytesOf("data:image/png;base64,iVBORw==")]).toEqual([0x89, 0x50, 0x4e, 0x47]);
    expect(() => bytesOf("data:text/plain,hello")).toThrow();
    expect(() => bytesOf("https://example.org")).toThrow();
  });
});
