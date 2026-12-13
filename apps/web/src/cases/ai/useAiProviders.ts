/**
 * The member's own AI providers, as the AI panel's views use them: loaded
 * once, filtered to those that can be used here, one chosen.
 */
import { useEffect, useState } from "react";

import { listAiProviders, type AiProvider } from "../../api/ai";
import { describeCaseError } from "../errors";
import { usableProviders } from "./aiText";

export interface ProviderState {
  /** null until loaded (or when not loaded at all). */
  providers: AiProvider[] | null;
  error: string | null;
}

export function useAiProviders(enabled: boolean): ProviderState {
  const [providers, setProviders] = useState<AiProvider[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!enabled) return;
    const controller = new AbortController();
    listAiProviders({ signal: controller.signal }).then(setProviders, (failure: unknown) => {
      if (!controller.signal.aborted) setError(describeCaseError(failure));
    });
    return () => {
      controller.abort();
    };
  }, [enabled]);
  return { providers, error };
}

/** The usable providers and the one chosen (the default unless the member picked another). */
export function useProviderChoice(state: ProviderState, localOnly: boolean) {
  const [chosen, setChosen] = useState<string | null>(null);
  const usable = state.providers === null ? [] : usableProviders(state.providers, localOnly);
  const provider =
    usable.find((p) => p.id === chosen) ?? usable.find((p) => p.is_default) ?? usable[0] ?? null;
  return { usable, provider, choose: setChosen };
}

/** Whether something stops the member from asking (an error, or no usable provider). */
export function blocked(state: ProviderState, usable: AiProvider[]): boolean {
  return state.error !== null || state.providers === null || usable.length === 0;
}
