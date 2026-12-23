import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { CommentThread, ThreadList } from "../../api/comments";
import { AuthContext, type AuthContextValue } from "../../auth/context";
import { emitLive } from "../../live/bus";
import { clearCookies, FakeApi, json, noContent, TEST_USER } from "../../test/fakeApi";
import { Comments } from "./Comments";
import { mentionedIn, mentionQuery, NO_COMMENTS, READ_ONLY_HINT } from "./commentText";

const CASE = "case-1";
const KEY = "domain:example.org";
const BASE = `/cases/${CASE}`;
const LIST = `${BASE}/comments?entity_key=${encodeURIComponent(KEY)}`;
const BEA = { user_id: "u-bea", display_name: "Bea Builder" };
const ME = { user_id: TEST_USER.id, display_name: TEST_USER.display_name };
let api: FakeApi;

beforeEach(() => {
  api = new FakeApi().install();
});

afterEach(() => {
  clearCookies();
});

function thread(overrides: Partial<CommentThread> = {}): CommentThread {
  return {
    id: "t-1",
    entity_key: KEY,
    resolved: false,
    resolved_at: null,
    resolved_by_name: null,
    created_at: "2026-12-22T10:00:00Z",
    updated_at: "2026-12-22T10:00:00Z",
    comments: [
      {
        id: "c-1",
        author_id: BEA.user_id,
        author_name: BEA.display_name,
        body: "Registered the day before the phish. @Ada Analyst can you check?",
        mentions: [ME],
        created_at: "2026-12-22T10:00:00Z",
        edited_at: null,
        deleted: false,
      },
    ],
    ...overrides,
  };
}

function list(overrides: Partial<ThreadList> = {}): ThreadList {
  return {
    threads: [thread()],
    members: [ME, BEA],
    can_comment: true,
    can_moderate: false,
    ...overrides,
  };
}

const auth: AuthContextValue = {
  state: { status: "signed_in", user: TEST_USER },
  login: vi.fn(),
  logout: vi.fn(),
  changePassword: vi.fn(),
};

function show(canEdit = true) {
  return render(
    <AuthContext.Provider value={auth}>
      <Comments caseId={CASE} entityKey={KEY} canEdit={canEdit} />
    </AuthContext.Provider>,
  );
}

describe("mention helpers", () => {
  it("finds the members named in a body", () => {
    expect(mentionedIn("hi @Bea Builder and @Ada Analyst", [ME, BEA]).sort()).toEqual(
      [ME.user_id, BEA.user_id].sort(),
    );
    expect(mentionedIn("email bea@example.org", [BEA])).toEqual([]);
  });

  it("reads the @query before the caret", () => {
    expect(mentionQuery("ask @be", 7)).toEqual({ start: 4, query: "be" });
    expect(mentionQuery("bea@ex", 6)).toBeNull();
    expect(mentionQuery("no mention", 10)).toBeNull();
  });
});

describe("Comments", () => {
  it("shows threads with their mentions marked", async () => {
    api.on("GET", LIST, () => json(list()));
    show();
    const item = await screen.findByRole("listitem", { name: "Comment by Bea Builder" });
    expect(item).toHaveTextContent("Registered the day before the phish.");
    expect(within(item).getByText("@Ada Analyst")).toHaveClass("comment__mention");
    // Bea's comment: not mine to edit or delete.
    expect(within(item).queryByRole("button", { name: "Edit" })).toBeNull();
    expect(within(item).queryByRole("button", { name: "Delete" })).toBeNull();
  });

  it("posts a comment that mentions a member picked from the list", async () => {
    let posted: unknown = null;
    api.on("GET", LIST, () => json(list({ threads: [] })));
    api.on("POST", `${BASE}/comments`, (init) => {
      posted = JSON.parse(init.body as string);
      return json(
        thread({
          id: "t-2",
          comments: [
            {
              id: "c-9",
              author_id: ME.user_id,
              author_name: ME.display_name,
              body: "Over to @Bea Builder",
              mentions: [BEA],
              created_at: "2026-12-23T10:00:00Z",
              edited_at: null,
              deleted: false,
            },
          ],
        }),
        201,
      );
    });
    show();
    expect(await screen.findByText(NO_COMMENTS)).toBeVisible();
    const box = screen.getByRole("combobox", { name: "New comment" });
    await userEvent.type(box, "Over to @be");
    const option = screen.getByRole("option", { name: "Bea Builder" });
    expect(option).toHaveAttribute("aria-selected", "true");
    await userEvent.keyboard("{Enter}");
    expect(box).toHaveValue("Over to @Bea Builder ");
    await userEvent.click(screen.getByRole("button", { name: "Comment" }));
    expect(await screen.findByRole("listitem", { name: "Comment by Ada Analyst" })).toBeVisible();
    expect(posted).toEqual({
      entity_key: KEY,
      body: "Over to @Bea Builder",
      mentions: [BEA.user_id],
    });
    expect(box).toHaveValue("");
  });

  it("replies, resolves and reopens a thread", async () => {
    api.on("GET", LIST, () => json(list()));
    api.on("POST", `${BASE}/comments`, () => json(thread(), 201));
    api.on("POST", `${BASE}/comment-threads/t-1/resolve`, () =>
      json(
        thread({
          resolved: true,
          resolved_at: "2026-12-23T10:00:00Z",
          resolved_by_name: "Ada Analyst",
        }),
      ),
    );
    api.on("POST", `${BASE}/comment-threads/t-1/reopen`, () => json(thread()));
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Reply" }));
    await userEvent.type(screen.getByRole("combobox", { name: "Reply" }), "Looking now");
    await userEvent.click(screen.getByRole("button", { name: "Reply" }));
    await waitFor(() => {
      expect(api.callsTo("POST", `${BASE}/comments`)).toHaveLength(1);
    });
    const [reply] = api.callsTo("POST", `${BASE}/comments`);
    expect(JSON.parse(reply?.init.body as string)).toMatchObject({
      thread_id: "t-1",
      body: "Looking now",
    });

    await userEvent.click(await screen.findByRole("button", { name: "Resolve" }));
    expect(await screen.findByText("Resolved thread · 1 comment")).toBeVisible();
    await userEvent.click(screen.getByText("Resolved thread · 1 comment"));
    expect(screen.getByText(/Resolved by Ada Analyst/)).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Reopen" }));
    expect(await screen.findByRole("button", { name: "Resolve" })).toBeVisible();
  });

  it("edits and deletes your own comment", async () => {
    const mine = thread({
      comments: [
        {
          id: "c-2",
          author_id: ME.user_id,
          author_name: ME.display_name,
          body: "First draft",
          mentions: [],
          created_at: "2026-12-22T10:00:00Z",
          edited_at: null,
          deleted: false,
        },
      ],
    });
    let threads = [mine];
    api.on("GET", LIST, () => json(list({ threads })));
    api.on("PATCH", `${BASE}/comments/c-2`, () =>
      json({
        ...mine,
        comments: [
          { ...mine.comments[0], body: "Second draft", edited_at: "2026-12-23T10:00:00Z" },
        ],
      }),
    );
    api.on("DELETE", `${BASE}/comments/c-2`, () => {
      threads = [];
      return noContent();
    });
    show();
    await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
    const box = screen.getByRole("combobox", { name: "Edit comment" });
    await userEvent.clear(box);
    await userEvent.type(box, "Second draft");
    await userEvent.click(screen.getByRole("button", { name: "Save" }));
    const item = await screen.findByRole("listitem", { name: "Comment by Ada Analyst" });
    await waitFor(() => {
      expect(item).toHaveTextContent("Second draft");
    });
    expect(item).toHaveTextContent("(edited)");

    await userEvent.click(within(item).getByRole("button", { name: "Delete" }));
    expect(within(item).getByText("Delete this comment?")).toBeVisible();
    await userEvent.click(within(item).getByRole("button", { name: "Delete" }));
    expect(await screen.findByText(NO_COMMENTS)).toBeVisible();
  });

  it("lets owners delete anyone's comment", async () => {
    api.on("GET", LIST, () => json(list({ can_moderate: true })));
    show();
    const item = await screen.findByRole("listitem", { name: "Comment by Bea Builder" });
    expect(within(item).getByRole("button", { name: "Delete" })).toBeVisible();
    expect(within(item).queryByRole("button", { name: "Edit" })).toBeNull();
  });

  it("is read-only for viewers", async () => {
    api.on("GET", LIST, () => json(list({ can_comment: false })));
    show(false);
    expect(await screen.findByText(READ_ONLY_HINT)).toBeVisible();
    expect(screen.queryByRole("combobox")).toBeNull();
    expect(screen.queryByRole("button", { name: "Reply" })).toBeNull();
  });

  it("shows why a comment was refused", async () => {
    api.on("GET", LIST, () => json(list({ threads: [] })));
    api.on("POST", `${BASE}/comments`, () =>
      json({ detail: "This entity has too many comment threads." }, 409),
    );
    show();
    await userEvent.type(await screen.findByRole("combobox", { name: "New comment" }), "Hello");
    await userEvent.click(screen.getByRole("button", { name: "Comment" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("too many comment threads");
  });

  it("loads again when someone else changes this entity's comments", async () => {
    api.on("GET", LIST, () => json(list()));
    show();
    await screen.findByRole("listitem", { name: "Comment by Bea Builder" });
    act(() => {
      // Your own change, another entity's: nothing to load.
      emitLive({ kind: "comments", by: ME.user_id, entity: KEY });
      emitLive({ kind: "comments", by: BEA.user_id, entity: "domain:example.net" });
      emitLive({ kind: "graph", by: BEA.user_id });
    });
    expect(api.callsTo("GET", LIST)).toHaveLength(1);
    act(() => {
      emitLive({ kind: "comments", by: BEA.user_id, entity: KEY });
    });
    await waitFor(() => {
      expect(api.callsTo("GET", LIST)).toHaveLength(2);
    });
  });

  it("says when comments could not be loaded", async () => {
    show();
    expect(await screen.findByText("Comments could not be loaded.")).toBeVisible();
  });
});
