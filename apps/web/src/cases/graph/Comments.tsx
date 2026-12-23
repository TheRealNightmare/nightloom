/**
 * Comments on an entity: threads of discussion with @mentions. Editors and
 * owners write; viewers read. Loaded lazily inside the entity's side panel.
 */
import { useEffect, useId, useRef, useState, type KeyboardEvent, type ReactNode } from "react";

import { RequestAbortedError } from "../../api/client";
import {
  COMMENT_MAX_LENGTH,
  deleteComment,
  editComment,
  listThreads,
  postComment,
  setThreadResolved,
  type Comment,
  type CommentInput,
  type CommentMember,
  type CommentThread,
  type ThreadList,
} from "../../api/comments";
import { useAuth } from "../../auth/context";
import { useLiveHint } from "../../live/bus";
import { describeCaseError } from "../errors";
import { RelativeTime } from "../RelativeTime";
import { mentionedIn, mentionQuery, NO_COMMENTS, READ_ONLY_HINT } from "./commentText";

import "../../styles/comments.css";

const LOAD_FAILED = "Comments could not be loaded.";
const PICKER_SIZE = 6;

/** The body with each mention marked. */
function Body({ comment }: { comment: Comment }) {
  if (comment.deleted)
    return <p className="comment__body comment__body--deleted">Comment deleted.</p>;
  const names = comment.mentions
    .map((member) => `@${member.display_name}`)
    .sort((a, b) => b.length - a.length);
  const parts: ReactNode[] = [];
  let rest = comment.body;
  let index = 0;
  while (rest.length > 0) {
    let first = -1;
    let found = "";
    for (const name of names) {
      const at = rest.indexOf(name);
      if (at >= 0 && (first < 0 || at < first)) {
        first = at;
        found = name;
      }
    }
    if (first < 0) {
      parts.push(rest);
      break;
    }
    if (first > 0) parts.push(rest.slice(0, first));
    parts.push(
      <span key={index} className="comment__mention">
        {found}
      </span>,
    );
    index += 1;
    rest = rest.slice(first + found.length);
  }
  return <p className="comment__body">{parts}</p>;
}

interface ComposerProps {
  label: string;
  members: CommentMember[];
  submitLabel: string;
  initial?: string;
  onSubmit: (input: CommentInput) => Promise<void>;
  onCancel?: () => void;
}

/** A comment box; typing "@" offers the case's members to mention. */
export function Composer({
  label,
  members,
  submitLabel,
  initial = "",
  onSubmit,
  onCancel,
}: ComposerProps) {
  const id = useId();
  const listId = `${id}-members`;
  const area = useRef<HTMLTextAreaElement>(null);
  const [body, setBody] = useState(initial);
  const [caret, setCaret] = useState(initial.length);
  const [active, setActive] = useState(0);
  const [dismissed, setDismissed] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const typing = mentionQuery(body, caret);
  const query = typing?.query.toLowerCase() ?? "";
  const matches =
    typing === null || dismissed === typing.start
      ? []
      : members
          .filter((member) => member.display_name.toLowerCase().includes(query))
          .slice(0, PICKER_SIZE);
  const open = matches.length > 0;
  const highlighted = Math.min(active, matches.length - 1);

  const pick = (member: CommentMember) => {
    if (typing === null) return;
    const insert = `@${member.display_name} `;
    const next = body.slice(0, typing.start) + insert + body.slice(caret);
    const position = typing.start + insert.length;
    setBody(next);
    setCaret(position);
    setActive(0);
    requestAnimationFrame(() => {
      area.current?.focus();
      area.current?.setSelectionRange(position, position);
    });
  };

  const submit = async () => {
    const text = body.trim();
    if (text.length === 0 || busy) return;
    setBusy(true);
    setError(null);
    try {
      await onSubmit({ body: text, mentions: mentionedIn(text, members) });
      setBody("");
      setCaret(0);
    } catch (caught: unknown) {
      setError(describeCaseError(caught));
    } finally {
      setBusy(false);
    }
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (open) {
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        const step = event.key === "ArrowDown" ? 1 : -1;
        setActive((highlighted + step + matches.length) % matches.length);
        return;
      }
      if (event.key === "Enter" || event.key === "Tab") {
        const member = matches[highlighted];
        if (member) {
          event.preventDefault();
          pick(member);
          return;
        }
      }
      if (event.key === "Escape") {
        event.preventDefault();
        setDismissed(typing?.start ?? null);
        return;
      }
    }
    if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
      event.preventDefault();
      void submit();
    }
  };

  return (
    <form
      className="comment-composer"
      onSubmit={(event) => {
        event.preventDefault();
        void submit();
      }}
    >
      <label className="visually-hidden" htmlFor={id}>
        {label}
      </label>
      <div className="comment-composer__field">
        <textarea
          ref={area}
          id={id}
          className="comment-composer__input"
          rows={3}
          maxLength={COMMENT_MAX_LENGTH}
          placeholder="Write a comment… type @ to mention someone"
          value={body}
          role="combobox"
          aria-expanded={open}
          aria-controls={listId}
          aria-autocomplete="list"
          {...(open ? { "aria-activedescendant": `${listId}-${String(highlighted)}` } : {})}
          onChange={(event) => {
            setBody(event.target.value);
            setCaret(event.target.selectionStart);
            setActive(0);
          }}
          onSelect={(event) => {
            setCaret(event.currentTarget.selectionStart);
          }}
          onKeyDown={onKeyDown}
        />
        <ul
          id={listId}
          role="listbox"
          aria-label="Mention a member"
          className="comment-composer__members"
          hidden={!open}
        >
          {matches.map((member, index) => (
            <li
              key={member.user_id}
              id={`${listId}-${String(index)}`}
              role="option"
              aria-selected={index === highlighted}
              className="comment-composer__member"
              onMouseDown={(event) => {
                event.preventDefault();
                pick(member);
              }}
            >
              {member.display_name}
            </li>
          ))}
        </ul>
      </div>
      {error !== null && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
      <div className="comment-composer__actions">
        {onCancel && (
          <button
            type="button"
            className="button button--ghost button--small"
            onClick={onCancel}
            disabled={busy}
          >
            Cancel
          </button>
        )}
        <button
          type="submit"
          className="button button--primary button--small"
          disabled={busy || body.trim().length === 0}
        >
          {submitLabel}
        </button>
      </div>
    </form>
  );
}

interface ThreadProps {
  caseId: string;
  thread: CommentThread;
  members: CommentMember[];
  writable: boolean;
  moderator: boolean;
  userId: string | null;
  onChanged: (thread: CommentThread) => void;
  onReload: () => void;
}

function CommentItem({
  caseId,
  comment,
  members,
  writable,
  moderator,
  userId,
  onChanged,
  onReload,
}: Omit<ThreadProps, "thread"> & { comment: Comment }) {
  const [editing, setEditing] = useState(false);
  const [confirming, setConfirming] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const own = userId !== null && comment.author_id === userId;
  const author = comment.author_name ?? "Deleted user";

  const remove = async () => {
    setError(null);
    try {
      await deleteComment(caseId, comment.id);
      onReload();
    } catch (caught: unknown) {
      setConfirming(false);
      setError(describeCaseError(caught));
    }
  };

  return (
    <li className="comment" aria-label={`Comment by ${author}`}>
      <p className="comment__meta">
        <span className="comment__author">{author}</span> ·{" "}
        <RelativeTime iso={comment.created_at} />
        {comment.edited_at !== null && !comment.deleted && (
          <span className="comment__edited"> (edited)</span>
        )}
      </p>
      {editing ? (
        <Composer
          label="Edit comment"
          members={members}
          submitLabel="Save"
          initial={comment.body}
          onCancel={() => {
            setEditing(false);
          }}
          onSubmit={async (input) => {
            onChanged(await editComment(caseId, comment.id, input));
            setEditing(false);
          }}
        />
      ) : (
        <Body comment={comment} />
      )}
      {writable && !comment.deleted && !editing && (own || moderator) && (
        <div className="comment__actions">
          {own && (
            <button
              type="button"
              className="link-button"
              onClick={() => {
                setEditing(true);
              }}
            >
              Edit
            </button>
          )}
          {confirming ? (
            <>
              <span>Delete this comment?</span>
              <button
                type="button"
                className="link-button link-button--danger"
                onClick={() => void remove()}
              >
                Delete
              </button>
              <button
                type="button"
                className="link-button"
                onClick={() => {
                  setConfirming(false);
                }}
              >
                Keep
              </button>
            </>
          ) : (
            <button
              type="button"
              className="link-button"
              onClick={() => {
                setConfirming(true);
              }}
            >
              Delete
            </button>
          )}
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

function Thread(props: ThreadProps) {
  const { caseId, thread, members, writable, onChanged } = props;
  const [replying, setReplying] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const count = thread.comments.length;

  const toggle = async () => {
    setError(null);
    try {
      onChanged(await setThreadResolved(caseId, thread.id, !thread.resolved));
    } catch (caught: unknown) {
      setError(describeCaseError(caught));
    }
  };

  const body = (
    <>
      <ol className="comment-thread__comments">
        {thread.comments.map((comment) => (
          <CommentItem key={comment.id} {...props} comment={comment} />
        ))}
      </ol>
      {thread.resolved && thread.resolved_at !== null && (
        <p className="panel__text">
          Resolved{thread.resolved_by_name !== null ? ` by ${thread.resolved_by_name}` : ""}{" "}
          <RelativeTime iso={thread.resolved_at} />.
        </p>
      )}
      {writable &&
        (replying ? (
          <Composer
            label="Reply"
            members={members}
            submitLabel="Reply"
            onCancel={() => {
              setReplying(false);
            }}
            onSubmit={async (input) => {
              onChanged(await postComment(caseId, thread.entity_key, input, thread.id));
              setReplying(false);
            }}
          />
        ) : (
          <div className="comment-thread__actions">
            <button
              type="button"
              className="link-button"
              onClick={() => {
                setReplying(true);
              }}
            >
              Reply
            </button>
            <button type="button" className="link-button" onClick={() => void toggle()}>
              {thread.resolved ? "Reopen" : "Resolve"}
            </button>
          </div>
        ))}
      {error !== null && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
    </>
  );

  if (thread.resolved) {
    return (
      <li className="comment-thread comment-thread--resolved">
        <details>
          <summary>
            Resolved thread · {count} comment{count === 1 ? "" : "s"}
          </summary>
          {body}
        </details>
      </li>
    );
  }
  return <li className="comment-thread">{body}</li>;
}

/** The entity's comment threads, open ones first. */
export function Comments({
  caseId,
  entityKey,
  canEdit,
}: {
  caseId: string;
  entityKey: string;
  canEdit: boolean;
}) {
  const { state } = useAuth();
  const userId = state.status === "signed_in" ? state.user.id : null;
  const [loaded, setLoaded] = useState<{ for: string; data: ThreadList | null } | null>(null);
  const [reload, setReload] = useState(0);
  const current = `${caseId}/${entityKey}`;
  // Someone else wrote, edited or resolved here: load the threads again.
  useLiveHint((hint) => {
    const here = hint.kind === "comments" && hint.entity === entityKey;
    if ((here && (hint.by === null || hint.by !== userId)) || hint.kind === "resync") {
      setReload((value) => value + 1);
    }
  });

  useEffect(() => {
    const controller = new AbortController();
    listThreads(caseId, entityKey, { signal: controller.signal }).then(
      (data) => {
        setLoaded({ for: current, data });
      },
      (caught: unknown) => {
        if (caught instanceof RequestAbortedError) return;
        setLoaded({ for: current, data: null });
      },
    );
    return () => {
      controller.abort();
    };
  }, [caseId, entityKey, current, reload]);

  const data = loaded?.for === current ? loaded.data : undefined;
  const replace = (thread: CommentThread) => {
    setLoaded((previous) => {
      if (previous?.for !== current || !previous.data) return previous;
      const others = previous.data.threads.filter((item) => item.id !== thread.id);
      const known = others.length < previous.data.threads.length;
      return {
        for: current,
        data: {
          ...previous.data,
          threads: known
            ? previous.data.threads.map((item) => (item.id === thread.id ? thread : item))
            : [thread, ...others],
        },
      };
    });
  };

  const heading = <h3 className="panel__section">Comments</h3>;
  if (data === undefined) {
    return (
      <section aria-label="Comments" aria-busy="true">
        {heading}
        <p className="panel__text">Loading comments…</p>
      </section>
    );
  }
  if (data === null) {
    return (
      <section aria-label="Comments">
        {heading}
        <p className="panel__text">{LOAD_FAILED}</p>
      </section>
    );
  }

  const writable = canEdit && data.can_comment;
  const shared = {
    caseId,
    members: data.members,
    writable,
    moderator: data.can_moderate,
    userId,
    onChanged: replace,
    onReload: () => {
      setReload((value) => value + 1);
    },
  };
  return (
    <section aria-label="Comments" className="comments">
      {heading}
      {data.threads.length === 0 && <p className="panel__text">{NO_COMMENTS}</p>}
      {data.threads.length > 0 && (
        <ul className="comments__threads">
          {data.threads.map((thread) => (
            <Thread key={thread.id} {...shared} thread={thread} />
          ))}
        </ul>
      )}
      {writable ? (
        <Composer
          label="New comment"
          members={data.members}
          submitLabel="Comment"
          onSubmit={async (input) => {
            replace(await postComment(caseId, entityKey, input));
          }}
        />
      ) : (
        !canEdit && !data.can_comment && <p className="panel__text">{READ_ONLY_HINT}</p>
      )}
    </section>
  );
}

export default Comments;
