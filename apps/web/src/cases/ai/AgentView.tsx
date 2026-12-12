/**
 * The AI panel's Agent view: the member's own conversations about the case.
 * The agent answers with the member's AI provider and may propose lookups;
 * each proposal runs only when the member presses Run (through the ordinary
 * job or run endpoints, with all their checks), and is then marked started.
 * While an answer is being written the view asks again every 2.5 seconds.
 */
import { useEffect, useId, useState, type SubmitEvent } from "react";

import {
  askAgent,
  deleteConversation,
  getConversation,
  listConversations,
  MAX_QUESTION_CHARS,
  setProposalStatus,
  type AgentMessage,
  type AgentProposal,
  type Conversation,
  type ConversationSummary,
} from "../../api/agent";
import { describeCaseError } from "../errors";
import { Loading } from "../Feedback";
import {
  AGENT_EMPTY,
  AGENT_PRIVACY,
  NEW_CONVERSATION,
  proposalStatusText,
  proposalText,
  thinkingText,
} from "./aiText";
import { ProviderChoice, ProviderHint } from "./providers";
import { blocked, useProviderChoice, type ProviderState } from "./useAiProviders";
import { SummaryBody } from "./SummaryView";

export const AGENT_POLL_MS = 2500;

const isPendingMessage = (message: AgentMessage) =>
  message.status === "queued" || message.status === "running";

interface AgentViewProps {
  caseId: string;
  localOnly: boolean;
  providers: ProviderState;
  /** Runs a proposal (jobs or a profile run); rejects with the API's error. */
  onRun: (proposal: AgentProposal) => Promise<unknown>;
}

function Proposal({
  proposal,
  onRun,
  onDismiss,
}: {
  proposal: AgentProposal;
  onRun: () => Promise<void>;
  onDismiss: () => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const label = proposalText(proposal);
  const act = (action: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    action().then(
      () => {
        setBusy(false);
      },
      (failure: unknown) => {
        setBusy(false);
        setError(describeCaseError(failure));
      },
    );
  };
  const done = proposalStatusText(proposal.status);
  return (
    <li className="agent-proposal" aria-label={label} data-status={proposal.status}>
      <p className="agent-proposal__title">{label}</p>
      {proposal.reason !== "" && <p className="agent-proposal__reason">{proposal.reason}</p>}
      {done !== null ? (
        <p className="agent-proposal__done">{done}</p>
      ) : (
        <div className="button-row">
          <button
            type="button"
            className="button button--primary"
            disabled={busy}
            onClick={() => {
              act(onRun);
            }}
          >
            Run
          </button>
          <button
            type="button"
            className="link-button"
            disabled={busy}
            onClick={() => {
              act(onDismiss);
            }}
          >
            Dismiss
          </button>
        </div>
      )}
      {error !== null && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
    </li>
  );
}

export function AgentView({ caseId, localOnly, providers, onRun }: AgentViewProps) {
  const questionId = useId();
  const pickerId = useId();
  const [list, setList] = useState<ConversationSummary[] | null>(null);
  const [conversation, setConversation] = useState<Conversation | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [question, setQuestion] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { usable, provider, choose } = useProviderChoice(providers, localOnly);

  // The list, then the most recent conversation.
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    listConversations(caseId, { signal })
      .then(async (rows) => {
        setList(rows);
        const latest = rows[0];
        if (latest !== undefined)
          setConversation(await getConversation(caseId, latest.id, { signal }));
      })
      .catch((failure: unknown) => {
        if (!signal.aborted) setLoadError(describeCaseError(failure));
      });
    return () => {
      controller.abort();
    };
  }, [caseId]);

  const pending = conversation?.messages.some(isPendingMessage) ?? false;
  const conversationId = conversation?.id ?? null;
  useEffect(() => {
    if (!pending || conversationId === null) return;
    const controller = new AbortController();
    const timer = setInterval(() => {
      getConversation(caseId, conversationId, { signal: controller.signal }).then(
        setConversation,
        () => {
          // A missed poll is retried at the next tick.
        },
      );
    }, AGENT_POLL_MS);
    return () => {
      clearInterval(timer);
      controller.abort();
    };
  }, [caseId, conversationId, pending]);

  const open = (id: string) => {
    setError(null);
    if (id === "") {
      setConversation(null);
      return;
    }
    getConversation(caseId, id).then(setConversation, (failure: unknown) => {
      setError(describeCaseError(failure));
    });
  };

  const send = (event: SubmitEvent<HTMLFormElement>) => {
    event.preventDefault();
    const text = question.trim();
    if (text === "" || provider === null) return;
    setSending(true);
    setError(null);
    askAgent(caseId, conversationId, text, provider.id).then(
      (updated) => {
        setSending(false);
        setQuestion("");
        setConversation(updated);
        setList((rows) => [updated, ...(rows ?? []).filter((row) => row.id !== updated.id)]);
      },
      (failure: unknown) => {
        setSending(false);
        setError(describeCaseError(failure));
      },
    );
  };

  const remove = () => {
    if (conversation === null) return;
    const id = conversation.id;
    deleteConversation(caseId, id).then(
      () => {
        setConversation(null);
        setList((rows) => (rows ?? []).filter((row) => row.id !== id));
      },
      (failure: unknown) => {
        setError(describeCaseError(failure));
      },
    );
  };

  const mark = async (
    message: AgentMessage,
    index: number,
    status: "started" | "dismissed",
  ): Promise<void> => {
    if (conversation === null) return;
    const updated = await setProposalStatus(caseId, conversation.id, message.id, index, status);
    setConversation((current) =>
      current === null
        ? current
        : {
            ...current,
            messages: current.messages.map((m) => (m.id === updated.id ? updated : m)),
          },
    );
  };

  const canAsk = !blocked(providers, usable);

  return (
    <div className="ai-panel__view">
      {loadError !== null && (
        <p className="form-error" role="alert">
          {loadError}
        </p>
      )}
      {list === null && loadError === null && <Loading label="Loading your conversations…" />}
      {list !== null && list.length > 0 && (
        <div className="agent__bar">
          <div className="field agent__picker">
            <label className="field__label" htmlFor={pickerId}>
              Conversation
            </label>
            <select
              id={pickerId}
              className="field__input"
              value={conversationId ?? ""}
              onChange={(event) => {
                open(event.target.value);
              }}
            >
              <option value="">{NEW_CONVERSATION}</option>
              {list.map((row) => (
                <option key={row.id} value={row.id}>
                  {row.title}
                </option>
              ))}
            </select>
          </div>
          {conversation !== null && (
            <button type="button" className="link-button" onClick={remove}>
              Delete this conversation
            </button>
          )}
        </div>
      )}

      {conversation === null ? (
        list !== null && <p className="jobs-panel__empty">{AGENT_EMPTY}</p>
      ) : (
        <ol className="agent__messages" aria-label="Messages">
          {conversation.messages.map((message) => (
            <li key={message.id} className="agent__message" data-role={message.role}>
              {message.role === "user" ? (
                <p className="agent__question">
                  <span className="agent__who">You</span> {message.content}
                </p>
              ) : isPendingMessage(message) ? (
                <p className="ai-panel__status" role="status">
                  {thinkingText(message)}
                </p>
              ) : message.status === "failed" ? (
                <p className="form-error">{message.error ?? "The agent failed."}</p>
              ) : (
                <div className="agent__answer">
                  <span className="agent__who">Agent</span>
                  {message.content !== null && message.content !== "" && (
                    <SummaryBody text={message.content} />
                  )}
                  {message.proposals.length > 0 && (
                    <ul className="agent__proposals" aria-label="Proposed lookups">
                      {message.proposals.map((proposal, index) => (
                        <Proposal
                          key={`${message.id}-${String(index)}`}
                          proposal={proposal}
                          onRun={async () => {
                            await onRun(proposal);
                            await mark(message, index, "started");
                          }}
                          onDismiss={() => mark(message, index, "dismissed")}
                        />
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </li>
          ))}
        </ol>
      )}

      {error !== null && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <ProviderHint state={providers} usable={usable} localOnly={localOnly} />
      {canAsk && (
        <form className="agent__ask" aria-label="Ask the agent" onSubmit={send}>
          <div className="field">
            <label className="field__label" htmlFor={questionId}>
              Your question
            </label>
            <textarea
              id={questionId}
              className="field__input"
              rows={2}
              maxLength={MAX_QUESTION_CHARS}
              value={question}
              onChange={(event) => {
                setQuestion(event.target.value);
              }}
            />
          </div>
          <ProviderChoice usable={usable} provider={provider} onChoose={choose}>
            <button
              type="submit"
              className="button button--primary"
              disabled={sending || pending || question.trim() === ""}
            >
              {sending || pending ? "Waiting for the answer…" : "Ask"}
            </button>
          </ProviderChoice>
        </form>
      )}
      <p className="ai-panel__privacy">{AGENT_PRIVACY}</p>
    </div>
  );
}
