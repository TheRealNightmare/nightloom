/** The signed-in user's own AI providers: adding, testing, choosing a model, removing. */
import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { AiPresets, AiProvider } from "../api/ai";
import { clearCookies, FakeApi, json, READY_BODY, TEST_USER } from "../test/fakeApi";
import { renderApp } from "../test/renderApp";
import { AI_NOT_SET_UP } from "./aiText";

const PATH = "/me/ai-providers";
const KEY = "sk-live-0123456789abcdefwxyz";

const PRESETS: AiPresets = {
  items: [
    {
      slug: "openai",
      title: "OpenAI",
      needs_key: true,
      base_url: "https://api.openai.com/v1",
      key_help: "https://platform.openai.com/api-keys",
    },
    {
      slug: "anthropic",
      title: "Anthropic",
      needs_key: true,
      base_url: "https://api.anthropic.com/v1",
      key_help: null,
    },
    {
      slug: "custom",
      title: "Other OpenAI-compatible API",
      needs_key: true,
      base_url: null,
      key_help: null,
    },
    {
      slug: "local",
      title: "Local model server",
      needs_key: false,
      base_url: null,
      key_help: null,
    },
  ],
  local_urls: ["http://ollama:11434/v1"],
  enabled: true,
};

function provider(overrides: Partial<AiProvider> = {}): AiProvider {
  return {
    id: "p-1",
    preset: "openai",
    preset_title: "OpenAI",
    label: "OpenAI",
    base_url: "https://api.openai.com/v1",
    local: false,
    key_hint: "sk-…wxyz",
    model: null,
    is_default: true,
    test_status: "untested",
    tested_at: null,
    test_message: null,
    models: [],
    created_at: "2026-12-12T10:00:00Z",
    ...overrides,
  };
}

let api: FakeApi;
let presets: AiPresets;
let providers: AiProvider[];

beforeEach(() => {
  presets = PRESETS;
  providers = [];
  api = new FakeApi()
    .on("GET", "/ready", () => json(READY_BODY))
    .on("GET", "/auth/me", () => json(TEST_USER))
    .on("GET", `${PATH}/presets`, () => json(presets))
    .on("GET", PATH, () => json({ items: providers }))
    .install();
  document.cookie = "nightloom_csrf=csrf-token";
});

afterEach(() => {
  clearCookies();
  vi.useRealTimers();
});

async function openPage() {
  renderApp("/account/ai");
  const heading = await screen.findByRole("heading", { name: "AI providers", level: 1 });
  await waitFor(() => {
    expect(screen.queryByText("Loading your AI providers…")).toBeNull();
  });
  return heading;
}

const bodyOf = (method: string, url: string): unknown =>
  JSON.parse(api.callsTo(method, url).at(-1)?.init.body as string);

describe("AI providers page", () => {
  it("is reached from the user menu", async () => {
    renderApp("/cases");
    await userEvent.click(await screen.findByRole("button", { name: /Ada Analyst/ }));
    await userEvent.click(screen.getByRole("menuitem", { name: "AI providers" }));
    expect(await screen.findByRole("heading", { name: "AI providers", level: 1 })).toBeVisible();
    // The title is set in an effect after the page renders.
    await waitFor(() => {
      expect(document.title).toMatch(/^AI providers/);
    });
  });

  it("adds a provider with its key, then tests it at once", async () => {
    const added = provider();
    api.on("POST", PATH, () => json(added, 201));
    api.on("POST", `${PATH}/p-1/test`, () => json({ ...added, test_status: "testing" }, 202));
    await openPage();
    const form = screen.getByRole("form", { name: "Add an AI provider" });
    expect(within(form).getByRole("link", { name: "Get an API key from OpenAI" })).toHaveAttribute(
      "href",
      "https://platform.openai.com/api-keys",
    );
    await userEvent.type(within(form).getByLabelText("API key"), KEY);
    await userEvent.type(within(form).getByLabelText("Name (optional)"), "Work");
    await userEvent.click(within(form).getByRole("button", { name: "Add and test" }));
    expect(bodyOf("POST", PATH)).toEqual({ preset: "openai", label: "Work", api_key: KEY });
    expect(api.callsTo("POST", `${PATH}/p-1/test`)).toHaveLength(1);
    const card = await screen.findByRole("listitem", { name: "OpenAI" });
    expect(card).toHaveTextContent("Testing…");
    expect(card).toHaveTextContent("sk-…wxyz");
    expect(card).not.toHaveTextContent(KEY);
    // The key field is emptied.
    expect(within(form).getByLabelText("API key")).toHaveValue("");
  });

  it("follows a running test until it ends, and saves the chosen model", async () => {
    providers = [provider({ test_status: "testing" })];
    await openPage();
    const card = screen.getByRole("listitem", { name: "OpenAI" });
    expect(card).toHaveTextContent("Asking the provider for its models…");
    providers = [provider({ test_status: "ok", models: ["gpt-a", "gpt-b"] })];
    await waitFor(
      () => {
        expect(card).toHaveTextContent("The key works: 2 models available.");
      },
      { timeout: 4000 },
    );
    api.on("PATCH", `${PATH}/p-1`, () =>
      json(provider({ test_status: "ok", models: ["gpt-a", "gpt-b"], model: "gpt-b" })),
    );
    const field = within(card).getByLabelText("Model");
    await userEvent.type(field, "gpt-b");
    await userEvent.click(within(card).getByRole("button", { name: "Save model" }));
    expect(bodyOf("PATCH", `${PATH}/p-1`)).toEqual({ model: "gpt-b" });
    await waitFor(() => {
      expect(within(card).getByRole("button", { name: "Save model" })).toBeDisabled();
    });
  });

  it("shows why a test failed", async () => {
    providers = [
      provider({ test_status: "failed", test_message: "The provider refused the key (HTTP 401)." }),
    ];
    await openPage();
    const card = screen.getByRole("listitem", { name: "OpenAI" });
    expect(card).toHaveTextContent("Failed");
    expect(within(card).getByText("The provider refused the key (HTTP 401).")).toBeVisible();
    expect(within(card).getByRole("button", { name: "Test again" })).toBeEnabled();
  });

  it("replaces a key, makes another the default and removes one", async () => {
    providers = [
      provider(),
      provider({ id: "p-2", label: "Claude", preset: "anthropic", is_default: false }),
    ];
    api.on("PATCH", `${PATH}/p-1`, () => json(provider({ key_hint: "sk-…9999" })));
    api.on("PATCH", `${PATH}/p-2`, () =>
      json(provider({ id: "p-2", label: "Claude", preset: "anthropic", is_default: true })),
    );
    api.on("DELETE", `${PATH}/p-2`, () => new Response(null, { status: 204 }));
    await openPage();
    const first = screen.getByRole("listitem", { name: "OpenAI" });
    await userEvent.click(within(first).getByRole("button", { name: "Replace key" }));
    await userEvent.type(within(first).getByLabelText("New API key for OpenAI"), "sk-new-key-9999");
    await userEvent.click(within(first).getByRole("button", { name: "Save key" }));
    expect(bodyOf("PATCH", `${PATH}/p-1`)).toEqual({ api_key: "sk-new-key-9999" });
    expect(await within(first).findByText("sk-…9999")).toBeVisible();

    const second = screen.getByRole("listitem", { name: "Claude" });
    await userEvent.click(within(second).getByRole("button", { name: "Make default" }));
    expect(bodyOf("PATCH", `${PATH}/p-2`)).toEqual({ is_default: true });
    await waitFor(() => {
      expect(within(first).queryByText("Default")).toBeNull();
    });
    expect(within(second).getByText("Default")).toBeVisible();

    providers = [provider()];
    await userEvent.click(within(second).getByRole("button", { name: "Remove Claude" }));
    const dialog = screen.getByRole("dialog", { name: "Remove Claude?" });
    await userEvent.click(within(dialog).getByRole("button", { name: "Remove" }));
    expect(api.callsTo("DELETE", `${PATH}/p-2`)).toHaveLength(1);
    await waitFor(() => {
      expect(screen.queryByRole("listitem", { name: "Claude" })).toBeNull();
    });
  });

  it("adds a local model server without a key", async () => {
    api.on("POST", PATH, () =>
      json(
        provider({
          preset: "local",
          label: "Local model server",
          base_url: "http://ollama:11434/v1",
          local: true,
          key_hint: null,
        }),
        201,
      ),
    );
    api.on("POST", `${PATH}/p-1/test`, () => json(provider({ test_status: "testing" }), 202));
    await openPage();
    const form = screen.getByRole("form", { name: "Add an AI provider" });
    await userEvent.selectOptions(within(form).getByLabelText("Provider"), "Local model server");
    expect(within(form).queryByLabelText("API key")).toBeNull();
    expect(within(form).getByLabelText("Model server")).toHaveValue("http://ollama:11434/v1");
    await userEvent.click(within(form).getByRole("button", { name: "Add and test" }));
    expect(bodyOf("POST", PATH)).toEqual({ preset: "local", base_url: "http://ollama:11434/v1" });
  });

  it("asks for a key, and shows the server's refusal", async () => {
    api.on("POST", PATH, () => json({ detail: "The base URL must be a public address." }, 422));
    await openPage();
    const form = screen.getByRole("form", { name: "Add an AI provider" });
    await userEvent.click(within(form).getByRole("button", { name: "Add and test" }));
    expect(within(form).getByRole("alert")).toHaveTextContent("OpenAI needs an API key.");
    expect(api.callsTo("POST", PATH)).toHaveLength(0);
    await userEvent.selectOptions(
      within(form).getByLabelText("Provider"),
      "Other OpenAI-compatible API",
    );
    await userEvent.type(within(form).getByLabelText("Base URL"), "https://10.0.0.1/v1");
    await userEvent.type(within(form).getByLabelText("API key"), KEY);
    await userEvent.click(within(form).getByRole("button", { name: "Add and test" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent(
      "The base URL must be a public address.",
    );
  });

  it("shows this month's usage", async () => {
    providers = [provider({ test_status: "ok" })];
    api.on("GET", "/me/ai-usage", () =>
      json({
        since: "2026-12-01T00:00:00Z",
        items: [
          {
            feature: "case_summary",
            preset: "openai",
            preset_title: "OpenAI",
            model: "gpt-test",
            requests: 3,
            input_tokens: 1200,
            output_tokens: 300,
          },
        ],
      }),
    );
    await openPage();
    const usage = await screen.findByRole("region", { name: "Used this month" });
    expect(usage).toHaveTextContent(
      "Case summaries with OpenAI · gpt-test: 3 requests, 1,200 tokens in, 300 out.",
    );
  });

  it("says when AI is not set up on the server", async () => {
    presets = { ...PRESETS, enabled: false };
    await openPage();
    expect(await screen.findByText(AI_NOT_SET_UP)).toBeVisible();
    expect(screen.queryByRole("form", { name: "Add an AI provider" })).toBeNull();
  });
});
