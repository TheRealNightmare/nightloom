/** Words for the AI providers page. */
import type { AiProvider, TestStatus } from "../api/ai";

export const AI_PAGE_INTRO =
  "Nightloom has no AI of its own: add a provider with your own API key, or a model server " +
  "your administrator set up. Only you can see or use your keys, administrators included. " +
  "They are encrypted, and after you save one Nightloom shows only its last characters.";

export const AI_PRIVACY_NOTE =
  "When you use an AI feature, the case data it needs is sent to the provider you chose, " +
  "with your key. A case's owner can allow only local model servers for that case.";

export const AI_NOT_SET_UP =
  "AI providers are not set up on this server. Your administrator needs to set " +
  "NIGHTLOOM_AI_SECRET (see the deployment guide, AI providers).";

export const STATUS_LABELS: Readonly<Record<TestStatus, string>> = {
  untested: "Not tested",
  testing: "Testing…",
  ok: "Works",
  failed: "Failed",
};

/** "api.openai.com", "ollama:11434": where requests go, without the scheme. */
export function hostOf(baseUrl: string): string {
  try {
    return new URL(baseUrl).host;
  } catch {
    return baseUrl;
  }
}

/** One line on what the last test found. */
export function testText(provider: AiProvider): string {
  switch (provider.test_status) {
    case "untested":
      return "Test it to check the key and list its models.";
    case "testing":
      return "Asking the provider for its models…";
    case "ok": {
      const count = provider.models.length;
      return `The key works: ${String(count)} ${count === 1 ? "model" : "models"} available.`;
    }
    case "failed":
      return provider.test_message ?? "The test failed.";
  }
}

const FEATURE_LABELS: Record<string, string> = { case_summary: "Case summaries" };

export const USAGE_NONE = "No AI requests yet this month.";

/** "Case summaries with OpenAI · gpt-test: 3 requests, 1,200 tokens in, 300 out." */
export function usageRowText(row: {
  feature: string;
  preset_title: string;
  model: string;
  requests: number;
  input_tokens: number;
  output_tokens: number;
}): string {
  const feature = FEATURE_LABELS[row.feature] ?? row.feature;
  const requests = `${row.requests.toLocaleString("en")} ${row.requests === 1 ? "request" : "requests"}`;
  return (
    `${feature} with ${row.preset_title} · ${row.model}: ${requests}, ` +
    `${row.input_tokens.toLocaleString("en")} tokens in, ${row.output_tokens.toLocaleString("en")} out.`
  );
}
