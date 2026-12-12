/**
 * The Graph tab's "AI summary" panel: the case's latest AI-written summary,
 * and, for editors and owners, a button to write a new one with one of their
 * own AI providers. While one is being written the panel asks again every
 * 2.5 seconds.
 *
 * The model's answer is shown as text only (headings, bullets, paragraphs);
 * it is never rendered as HTML and holds no links.
 */
import { useEffect, useId, useState, type ReactNode } from "react";
import { Link } from "react-router";

import { listAiProviders, type AiProvider } from "../../api/ai";
import { listAiSummaries, requestAiSummary, type AiSummary } from "../../api/aiSummaries";
import { describeCaseError } from "../errors";
import { Loading } from "../Feedback";
import {
  basisText,
  bylineText,
  isPending,
  pendingText,
  providerOption,
  summaryBlocks,
  SUMMARY_CANNOT_ASK,
  SUMMARY_DISCLAIMER,
  SUMMARY_LOCAL_ONLY,
  SUMMARY_NO_PROVIDER,
  SUMMARY_NONE,
  SUMMARY_PRIVACY,
  SUMMARY_TRUNCATED,
  usableProviders,
} from "./summaryText";

export const SUMMARY_POLL_MS = 2500;

interface SummaryPanelProps {
  caseId: string;
  /** Editors and owners (run_shuttles). */
  canRequest: boolean;
  /** The case allows only local AI models. */
  localOnly: boolean;
  onClose: () => void;
}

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

function useProviders(enabled: boolean) {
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

export function SummaryPanel({ caseId, canRequest, localOnly, onClose }: SummaryPanelProps) {
  const titleId = useId();
  const providerFieldId = useId();
  const { items, setItems, loadError } = useSummaries(caseId);
  const { providers, error: providersError } = useProviders(canRequest);
  const [chosen, setChosen] = useState<string | null>(null);
  const [asking, setAsking] = useState(false);
  const [askError, setAskError] = useState<string | null>(null);

  const usable = providers === null ? [] : usableProviders(providers, localOnly);
  const provider =
    usable.find((p) => p.id === chosen) ?? usable.find((p) => p.is_default) ?? usable[0] ?? null;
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

  let request: ReactNode = null;
  if (!canRequest) {
    request = <p className="summary-panel__hint">{SUMMARY_CANNOT_ASK}</p>;
  } else if (providersError !== null) {
    request = (
      <p className="form-error" role="alert">
        {providersError}
      </p>
    );
  } else if (providers === null) {
    request = null;
  } else if (providers.length === 0) {
    request = (
      <p className="summary-panel__hint">
        {SUMMARY_NO_PROVIDER} <Link to="/account/ai">Set up an AI provider</Link>
      </p>
    );
  } else if (usable.length === 0) {
    request = (
      <p className="summary-panel__hint">
        {localOnly ? SUMMARY_LOCAL_ONLY : "Choose a model for one of your AI providers first."}{" "}
        <Link to="/account/ai">Your AI providers</Link>
      </p>
    );
  } else {
    request = (
      <div className="summary-panel__ask">
        {usable.length > 1 && (
          <div className="field summary-panel__provider">
            <label className="field__label" htmlFor={providerFieldId}>
              AI provider
            </label>
            <select
              id={providerFieldId}
              className="field__input"
              value={provider?.id ?? ""}
              onChange={(event) => {
                setChosen(event.target.value);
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
        {usable.length === 1 && provider !== null && (
          <span className="summary-panel__using">With {providerOption(provider)}</span>
        )}
      </div>
    );
  }

  return (
    <section className="jobs-panel summary-panel" aria-labelledby={titleId}>
      <div className="jobs-panel__head">
        <h2 id={titleId} className="jobs-panel__title">
          AI summary
        </h2>
        <button type="button" className="link-button" onClick={onClose}>
          Close
        </button>
      </div>

      {loadError !== null && (
        <p className="form-error" role="alert">
          {loadError}
        </p>
      )}
      {items === null && loadError === null && <Loading label="Loading the summary…" />}

      {pending && (
        <p className="summary-panel__status" role="status">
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
          <p className="summary-panel__meta">
            {bylineText(shown)} {basisText(shown)}
          </p>
          {shown.truncated && <p className="summary-panel__meta">{SUMMARY_TRUNCATED}</p>}
          <p className="summary-panel__meta">{SUMMARY_DISCLAIMER}</p>
        </article>
      )}

      {request}
      {canRequest && <p className="summary-panel__privacy">{SUMMARY_PRIVACY}</p>}
    </section>
  );
}
