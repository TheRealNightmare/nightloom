/**
 * The Graph tab's AI panel: the case summary (every member) and the agent
 * (editors and owners, their own conversations), both with the member's own
 * AI providers.
 */
import { useId, useState } from "react";

import type { AgentProposal } from "../../api/agent";
import { AgentView } from "./AgentView";
import { AGENT_CANNOT_ASK } from "./aiText";
import { useAiProviders } from "./useAiProviders";
import { SummaryView } from "./SummaryView";

export type AiView = "summary" | "agent";

interface AiPanelProps {
  caseId: string;
  /** Editors and owners (run_shuttles): may ask for summaries and use the agent. */
  canRequest: boolean;
  localOnly: boolean;
  onRun: (proposal: AgentProposal) => Promise<unknown>;
  onClose: () => void;
}

export function AiPanel({ caseId, canRequest, localOnly, onRun, onClose }: AiPanelProps) {
  const titleId = useId();
  const [view, setView] = useState<AiView>("summary");
  const providers = useAiProviders(canRequest);
  return (
    <section className="jobs-panel ai-panel" aria-labelledby={titleId}>
      <div className="jobs-panel__head">
        <h2 id={titleId} className="jobs-panel__title">
          AI
        </h2>
        <div className="segmented" role="group" aria-label="AI tools">
          {(
            [
              ["summary", "Summary"],
              ["agent", "Agent"],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              className="segmented__option"
              aria-pressed={view === value}
              onClick={() => {
                setView(value);
              }}
            >
              {label}
            </button>
          ))}
        </div>
        <button type="button" className="link-button" onClick={onClose}>
          Close
        </button>
      </div>
      {view === "summary" ? (
        <SummaryView
          caseId={caseId}
          canRequest={canRequest}
          localOnly={localOnly}
          providers={providers}
        />
      ) : canRequest ? (
        <AgentView caseId={caseId} localOnly={localOnly} providers={providers} onRun={onRun} />
      ) : (
        <p className="ai-panel__hint">{AGENT_CANNOT_ASK}</p>
      )}
    </section>
  );
}
