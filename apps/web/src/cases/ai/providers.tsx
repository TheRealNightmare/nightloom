/**
 * Choosing one of the member's own AI providers in the AI panel: why none can
 * be used yet, and a select when there are several. See useAiProviders.ts.
 */
import { useId, type ReactNode } from "react";
import { Link } from "react-router";

import type { AiProvider } from "../../api/ai";
import { providerOption, SUMMARY_LOCAL_ONLY, SUMMARY_NO_PROVIDER } from "./aiText";
import type { ProviderState } from "./useAiProviders";

/** Why nothing can be asked yet (no provider, no model, nothing local), or nothing. */
export function ProviderHint({
  state,
  usable,
  localOnly,
}: {
  state: ProviderState;
  usable: AiProvider[];
  localOnly: boolean;
}) {
  if (state.error !== null) {
    return (
      <p className="form-error" role="alert">
        {state.error}
      </p>
    );
  }
  if (state.providers === null || usable.length > 0) return null;
  if (state.providers.length === 0) {
    return (
      <p className="ai-panel__hint">
        {SUMMARY_NO_PROVIDER} <Link to="/account/ai">Set up an AI provider</Link>
      </p>
    );
  }
  return (
    <p className="ai-panel__hint">
      {localOnly ? SUMMARY_LOCAL_ONLY : "Choose a model for one of your AI providers first."}{" "}
      <Link to="/account/ai">Your AI providers</Link>
    </p>
  );
}

/** A select when there are several usable providers, else a line naming the one used. */
export function ProviderChoice({
  usable,
  provider,
  onChoose,
  children,
}: {
  usable: AiProvider[];
  provider: AiProvider | null;
  onChoose: (id: string) => void;
  children?: ReactNode;
}) {
  const id = useId();
  return (
    <div className="ai-panel__ask">
      {usable.length > 1 && (
        <div className="field ai-panel__provider">
          <label className="field__label" htmlFor={id}>
            AI provider
          </label>
          <select
            id={id}
            className="field__input"
            value={provider?.id ?? ""}
            onChange={(event) => {
              onChoose(event.target.value);
            }}
          >
            {usable.map((p) => (
              <option key={p.id} value={p.id}>
                {providerOption(p)}
              </option>
            ))}
          </select>
        </div>
      )}
      {children}
      {usable.length === 1 && provider !== null && (
        <span className="ai-panel__using">With {providerOption(provider)}</span>
      )}
    </div>
  );
}
