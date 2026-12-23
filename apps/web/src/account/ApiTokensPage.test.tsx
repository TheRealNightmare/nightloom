import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it } from "vitest";

import type { ApiToken } from "../api/apiTokens";
import { EMPTY_PAGE } from "../test/caseFixtures";
import { clearCookies, FakeApi, json, noContent, READY_BODY, TEST_USER } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";
import { NO_TOKENS } from "./tokenText";

let api: FakeApi;
let items: ApiToken[];

function token(overrides: Partial<ApiToken> = {}): ApiToken {
  return {
    id: "t-1",
    name: "Work laptop",
    prefix: "nlt_ab12cd",
    created_at: "2026-12-20T10:00:00Z",
    expires_at: "2027-03-20T10:00:00Z",
    last_used_at: null,
    ...overrides,
  };
}

beforeEach(() => {
  items = [token()];
  api = new FakeApi()
    .on("GET", "/ready", () => json(READY_BODY))
    .on("GET", "/auth/me", () => json(TEST_USER))
    .on("GET", "/cases?limit=25", () => json(EMPTY_PAGE))
    .on("GET", "/api-tokens", () => json({ items, max_tokens: 2, lifetimes_days: [30, 90, 365] }))
    .on("POST", "/api-tokens", (init) => {
      const body = JSON.parse(init.body as string) as { name: string; days: number };
      return json(
        { token: "nlt_" + "s".repeat(43), item: token({ id: "t-2", name: body.name }) },
        201,
      );
    })
    .on("DELETE", "/api-tokens/t-1", () => noContent())
    .install();
});

afterEach(() => {
  clearCookies();
});

describe("API tokens", () => {
  it("is reached from the user menu", async () => {
    renderApp("/cases");
    await userEvent.click(await screen.findByRole("button", { name: /Ada Analyst/ }));
    await userEvent.click(screen.getByRole("menuitem", { name: "API tokens" }));
    expect(await screen.findByRole("heading", { name: "API tokens", level: 1 })).toBeVisible();
    await waitFor(() => {
      expect(document.title).toMatch(/^API tokens/);
    });
  });

  it("creates a token, shows it once, and stops at the limit", async () => {
    renderApp("/account/tokens");
    const table = await screen.findByRole("table", { name: "Your API tokens" });
    expect(within(table).getByRole("rowheader", { name: "Work laptop" })).toBeVisible();
    expect(within(table).getByText("nlt_ab12cd…")).toBeVisible();
    expect(within(table).getByText("Never")).toBeVisible();

    const name = screen.getByLabelText("Name");
    await userEvent.clear(name);
    await userEvent.type(name, "Firefox");
    await userEvent.selectOptions(screen.getByLabelText("Expires after"), "30");
    await userEvent.click(screen.getByRole("button", { name: "Create token" }));

    const shown = await screen.findByRole("status");
    expect(shown).toHaveTextContent("Your token “Firefox”.");
    expect(shown).toHaveTextContent("nlt_" + "s".repeat(43));
    expect(JSON.parse(api.callsTo("POST", "/api-tokens")[0]?.init.body as string)).toEqual({
      name: "Firefox",
      days: 30,
    });
    // Two tokens now, the most this server allows.
    expect(screen.getByRole("button", { name: "Create token" })).toBeDisabled();
    expect(screen.getByText(/the most you can keep/)).toBeVisible();

    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByText("nlt_" + "s".repeat(43))).toBeNull();
  });

  it("deletes a token after asking", async () => {
    renderApp("/account/tokens");
    await userEvent.click(await screen.findByRole("button", { name: "Delete Work laptop" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete Work laptop" }));
    expect(await screen.findByText(NO_TOKENS)).toBeVisible();
    expect(api.callsTo("DELETE", "/api-tokens/t-1")).toHaveLength(1);
  });
});
