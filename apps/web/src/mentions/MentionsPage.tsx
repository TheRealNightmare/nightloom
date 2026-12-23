import { useEffect, useState } from "react";
import { Link } from "react-router";

import { RequestAbortedError } from "../api/client";
import { listMentions, markMentionsRead, type MentionList } from "../api/comments";
import { useDocumentTitle } from "../app/documentTitle";
import { describeCaseError } from "../cases/errors";
import { LoadError, Loading } from "../cases/Feedback";
import { RelativeTime } from "../cases/RelativeTime";
import { MENTIONS_CHANGED_EVENT } from "../components/mentionsEvents";
import { useLiveHint } from "../live/bus";
import { graphLinkFor, MENTIONS_HINT, NO_MENTIONS } from "./mentionsText";

import "../styles/comments.css";

/** Your mentions inbox: open one to go to the entity, or mark them read. */
export function MentionsPage() {
  useDocumentTitle("Mentions");
  const [list, setList] = useState<MentionList | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  // A new mention, or mentions read in another tab: load the list again.
  useLiveHint((hint) => {
    if (hint.kind === "mentions" || hint.kind === "resync") setAttempt((n) => n + 1);
  });

  useEffect(() => {
    const controller = new AbortController();
    listMentions({ signal: controller.signal }).then(
      (value) => {
        setList(value);
        setLoadError(null);
      },
      (caught: unknown) => {
        if (!(caught instanceof RequestAbortedError)) setLoadError(describeCaseError(caught));
      },
    );
    return () => {
      controller.abort();
    };
  }, [attempt]);

  const markRead = async (ids: string[] | "all") => {
    setError(null);
    try {
      const unread = await markMentionsRead(ids);
      const now = new Date().toISOString();
      setList((previous) =>
        previous === null
          ? previous
          : {
              unread,
              items: previous.items.map((item) =>
                item.read_at === null && (ids === "all" || ids.includes(item.id))
                  ? { ...item, read_at: now }
                  : item,
              ),
            },
      );
      window.dispatchEvent(new Event(MENTIONS_CHANGED_EVENT));
    } catch (caught: unknown) {
      setError(describeCaseError(caught));
    }
  };

  return (
    <main className="page">
      <div className="page__header">
        <h1 className="page__title">Mentions</h1>
        {(list?.unread ?? 0) > 0 && (
          <button type="button" className="button" onClick={() => void markRead("all")}>
            Mark all read
          </button>
        )}
      </div>
      <p className="section__hint">{MENTIONS_HINT}</p>
      {error !== null && (
        <div className="form-error" role="alert">
          {error}
        </div>
      )}
      {list === null && loadError !== null && (
        <LoadError
          message={loadError}
          onRetry={() => {
            setLoadError(null);
            setAttempt((n) => n + 1);
          }}
        />
      )}
      {list === null && loadError === null && <Loading label="Loading mentions…" />}
      {list?.items.length === 0 && <p className="panel__text">{NO_MENTIONS}</p>}
      {list !== null && list.items.length > 0 && (
        <ul className="mentions__list" aria-label="Mentions">
          {list.items.map((item) => {
            const unread = item.read_at === null;
            return (
              <li key={item.id} className={unread ? "mention mention--unread" : "mention"}>
                <span className="mention__meta">
                  <span className="mention__where">
                    {item.author_name ?? "Deleted user"} mentioned you in {item.case_title}
                  </span>{" "}
                  · <RelativeTime iso={item.created_at} />
                  {unread && <span className="visually-hidden"> (unread)</span>}
                </span>
                <p className="mention__excerpt">{item.excerpt}</p>
                <span className="comment__actions">
                  <Link
                    to={graphLinkFor(item.case_id, item.entity_key)}
                    onClick={() => {
                      if (unread) void markRead([item.id]);
                    }}
                  >
                    Open in graph
                  </Link>
                  {unread && (
                    <button
                      type="button"
                      className="link-button"
                      onClick={() => void markRead([item.id])}
                    >
                      Mark read
                    </button>
                  )}
                </span>
              </li>
            );
          })}
        </ul>
      )}
    </main>
  );
}
