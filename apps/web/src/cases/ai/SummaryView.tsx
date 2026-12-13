/**
 * The AI panel's Summary view: the case's latest AI-written summary, and, for
 * editors and owners, a button to write a new one with one of their own AI
 * providers. While one is being written it asks again every 2.5 seconds.
 *
 * The model's answer is shown as text only (headings, bullets, paragraphs);
 * it is never rendered as HTML and holds no links.
 */
import { useEffect, useState } from "react";

import { listAiSummaries, requestAiSummary, type AiSummary } from "../../api/aiSummaries";
import { describeCaseError } from "../errors";
import { Loading } from "../Feedback";
import {
  basisText,
  bylineText,
  isPending,
  pendingText,
  summaryBlocks,
  SUMMARY_CANNOT_ASK,
  SUMMARY_DISCLAIMER,
  SUMMARY_NONE,
  SUMMARY_PRIVACY,
  SUMMARY_TRUNCATED,
} from "./aiText";
import { ProviderChoice, ProviderHint } from "./providers";
import { blocked, useProviderChoice, type ProviderState } from "./useAiProviders";

export const SUMMARY_POLL_MS = 2500;

export function SummaryBody({ text }: { text: string }) {
  return (
    <div className="summary-body">
      {summaryBlocks(text).map((block, index) => {
        const key = `${block.kind}-${String(index)}`;
        if (block.kind === "heading") return <h3 key={key}>{block.text}</h3>;
        if (block.kind === "list") {
          return (
            <ul key={key}>
              {block.items.map((item, itemIndex) => (
                <li key={`${key}-${String(itemIndex)}`}>{item}</li>
              ))}
            </ul>
          );
        }
        return <p key={key}>{block.text}</p>;
      })}
    </div>
  );
}

function useSummaries(caseId: string) {
  const [items, setItems] = useState<AiSummary[] | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const pending = items?.some(isPending) ?? false;

  useEffect(() => {
    const controller = new AbortController();
    listAiSummaries(caseId, { signal: controller.signal }).then(
      (rows) => {
        setItems(rows);
        setLoadError(null);
      },
      (error: unknown) => {
        if (!controller.signal.aborted) setLoadError(describeCaseError(error));
      },
    );
    return () => {
      controller.abort();
    };
  }, [caseId]);

  useEffect(() => {
    if (!pending) return;
    const controller = new AbortController();
    const timer = setInterval(() => {
      listAiSummaries(caseId, { signal: controller.signal }).then(setItems, () => {
        // A missed poll is retried at the next tick.
      });
    }, SUMMARY_POLL_MS);
    return () => {
      clearInterval(timer);
      controller.abort();
    };
  }, [caseId, pending]);

  return { items, setItems, loadError };
}

interface SummaryViewProps {
  caseId: string;
  /** Editors and owners (run_shuttles). */
  canRequest: boolean;
  /** The case allows only local AI models. */
  localOnly: boolean;
  providers: ProviderState;
}

export function SummaryView({ caseId, canRequest, localOnly, providers }: SummaryViewProps) {
  const { items, setItems, loadError } = useSummaries(caseId);
  const { usable, provider, choose } = useProviderChoice(providers, localOnly);
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState<string | null>(null);

  const latest = items?.[0] ?? null;
  const shown = items?.find((item) => item.status === "done" && item.text !== null) ?? null;
  const shownText = shown?.text ?? null;
  const pending = latest !== null && isPending(latest);
  // A failure newer than the summary shown.
  const failed = latest !== null && latest.status === "failed" ? latest : null;

  const ask = () => {
    if (provider === null) return;
    setAsking(true);
    setAskError(null);
    requestAiSummary(caseId, provider.id).then(
      (created) => {
        setAsking(false);
        setItems((rows) => [created, ...(rows ?? []).filter((row) => row.id !== created.id)]);
      },
      (error: unknown) => {
        setAsking(false);
        setAskError(describeCaseError(error));
      },
    );
  };

  return (
    <div className="ai-panel__view">
      {loadError !== null && (
        <p className="form-error" role="alert">
          {loadError}
        </p>
      )}
      {items === null && loadError === null && <Loading label="Loading the summary…" />}

      {pending && (
        <p className="ai-panel__status" role="status">
          {pendingText(latest)}
        </p>
      )}
      {failed !== null && (
        <p className="form-error" role="status">
          The last summary failed: {failed.error ?? "no reason was given."}
        </p>
      )}
      {askError !== null && (
        <p className="form-error" role="alert">
          {askError}
        </p>
      )}

      {items !== null && shown === null && !pending && (
        <p className="jobs-panel__empty">{SUMMARY_NONE}</p>
      )}
      {shown !== null && shownText !== null && (
        <article className="summary-panel__summary" aria-label="Latest summary">
          <SummaryBody text={shownText} />
          <p className="ai-panel__meta">
            {bylineText(shown)} {basisText(shown)}
          </p>
          {shown.truncated && <p className="ai-panel__meta">{SUMMARY_TRUNCATED}</p>}
          <p className="ai-panel__meta">{SUMMARY_DISCLAIMER}</p>
        </article>
      )}

      {!canRequest && <p className="ai-panel__hint">{SUMMARY_CANNOT_ASK}</p>}
      {canRequest && <ProviderHint state={providers} usable={usable} localOnly={localOnly} />}
      {canRequest && !blocked(providers, usable) && (
        <ProviderChoice usable={usable} provider={provider} onChoose={choose}>
          <button
            type="button"
            className="button button--primary"
            disabled={asking || pending}
            onClick={ask}
          >
            {asking || pending
              ? "Summarizing…"
              : shown === null
                ? "Summarize the case"
                : "Summarize again"}
          </button>
        </ProviderChoice>
      )}
      {canRequest && <p className="ai-panel__privacy">{SUMMARY_PRIVACY}</p>}
    </div>
  );
}
