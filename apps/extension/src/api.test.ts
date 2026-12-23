import { describe, expect, it } from "vitest";

import { ApiError, Nightloom } from "./api.js";

interface Call {
  url: string;
  init: RequestInit;
}

function fake(replies: Record<string, [number, unknown]>) {
  const calls: Call[] = [];
  const fetchImpl = (url: string, init: RequestInit = {}) => {
    calls.push({ url, init });
    const path = url.replace("https://n.example.org/api/v1", "");
    const reply = replies[`${init.method ?? "GET"} ${path.split("?")[0] ?? ""}`];
    if (reply === undefined) return Promise.reject(new TypeError("Failed to fetch"));
    const [status, body] = reply;
    return Promise.resolve(
      new Response(body === undefined ? "not json" : JSON.stringify(body), { status }),
    );
  };
  return { calls, client: new Nightloom("https://n.example.org", "nlt_secret", fetchImpl) };
}

describe("Nightloom", () => {
  it("sends the token, never cookies", async () => {
    const { calls, client } = fake({
      "GET /api-tokens/current": [200, { display_name: "Ada Analyst" }],
    });
    expect(await client.me()).toEqual({ displayName: "Ada Analyst" });
    const headers = calls[0]!.init.headers as Record<string, string>;
    expect(headers["Authorization"]).toBe("Bearer nlt_secret");
    expect(calls[0]!.init.credentials).toBe("omit");
  });

  it("lists only open cases you can add to", async () => {
    const { calls, client } = fake({
      "GET /cases": [
        200,
        {
          items: [
            { id: "c1", title: "Phishing wave", my_role: "owner" },
            { id: "c2", title: "Read only", my_role: "viewer" },
            { id: "c3", title: "Shared", my_role: "editor" },
            "junk",
          ],
        },
      ],
    });
    expect(await client.writableCases()).toEqual([
      { id: "c1", title: "Phishing wave", role: "owner" },
      { id: "c3", title: "Shared", role: "editor" },
    ]);
    expect(calls[0]!.url).toContain("/cases?limit=200&status=open");
  });

  it("adds entities, finds entities and keeps files", async () => {
    const { calls, client } = fake({
      "POST /cases/c1/entities": [201, { key: "domain:example.org" }],
      "POST /cases/c1/extractions": [
        201,
        {
          findings: [
            { type: "domain", value: "x.org", key: "domain:x.org", written: "x.org", context: "c" },
            { type: "broken" },
          ],
          person_skipped: 2,
        },
      ],
      "POST /cases/c1/evidence-items": [201, { id: "e1" }],
    });
    expect(await client.addEntity("c1", "domain", "Example.org", "note")).toEqual({
      created: true,
      key: "domain:example.org",
    });
    expect(JSON.parse(calls[0]!.init.body as string)).toEqual({
      type: "domain",
      value: "Example.org",
      note: "note",
    });
    const found = await client.findEntities("c1", "text");
    expect(found.personSkipped).toBe(2);
    expect(found.findings.map((f) => f.key)).toEqual(["domain:x.org"]);
    expect(JSON.parse(calls[1]!.init.body as string)).toEqual({ text: "text", use_ai: false });

    expect(await client.keepFile("c1", new Uint8Array([1, 2]), "s.png", "d")).toEqual({
      kept: true,
      id: "e1",
    });
    const upload = calls[2]!;
    expect(upload.url).toContain("evidence-items?filename=s.png&description=d");
    expect((upload.init.headers as Record<string, string>)["Content-Type"]).toBe(
      "application/octet-stream",
    );
    expect(client.caseUrl("c 1")).toBe("https://n.example.org/cases/c%201/graph");
  });

  it("tells a duplicate file from a failure", async () => {
    const { client } = fake({
      "POST /cases/c1/evidence-items": [409, { detail: { message: "Kept already", id: "e9" } }],
    });
    expect(await client.keepFile("c1", new Uint8Array([1]), "s.png", "d")).toEqual({
      kept: false,
      id: "e9",
    });
  });

  it("explains failures", async () => {
    const { client } = fake({
      "GET /api-tokens/current": [401, { detail: "Not authenticated." }],
      "GET /cases": [500, undefined],
      "POST /cases/c1/entities": [422, { detail: [{ msg: "Not a domain" }] }],
      "POST /cases/c1/extractions": [404, {}],
    });
    await expect(client.me()).rejects.toMatchObject({ status: 401, message: "Not authenticated." });
    await expect(client.writableCases()).rejects.toThrow("Nightloom answered with an error (500).");
    await expect(client.addEntity("c1", "domain", "x", "n")).rejects.toThrow("Not a domain");
    await expect(client.findEntities("c1", "t")).rejects.toThrow("could not find that case");
    const offline = new Nightloom("https://n.example.org", "t", () =>
      Promise.reject(new TypeError("offline")),
    );
    await expect(offline.me()).rejects.toEqual(
      new ApiError(0, "Could not reach https://n.example.org."),
    );
  });
});
