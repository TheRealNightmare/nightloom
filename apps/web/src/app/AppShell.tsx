import { useEffect } from "react";
import { Outlet, useMatch } from "react-router";

import type { User } from "../api/client";
import { useReadiness } from "../api/useReadiness";
import { TopBar } from "../components/TopBar";
import { UserMenu } from "../components/UserMenu";

/**
 * Keeps one live update stream open: the case's on a case page (who else is
 * here, what changed), else only your own (mentions). Loaded on demand.
 */
function useLiveStream(): void {
  const caseId = useMatch("/cases/:caseId/*")?.params.caseId ?? null;
  const live = caseId === "new" ? null : caseId;
  useEffect(() => {
    if (typeof EventSource === "undefined") return;
    let close: (() => void) | null = null;
    let cancelled = false;
    void import("../live/connection").then(({ openLive }) => {
      if (!cancelled) close = openLive(live);
    });
    return () => {
      cancelled = true;
      close?.();
    };
  }, [live]);
}

/** Top bar (logo, navigation, API status, user menu) above the current page. */
export function AppShell({ user }: { user: User }) {
  const { readiness, recheck } = useReadiness();
  useLiveStream();
  const demo = useMatch("/demo") !== null;
  return (
    <div className="app">
      <TopBar
        readiness={readiness}
        onRecheck={recheck}
        demo={demo}
        admin={user.role === "admin"}
        account={<UserMenu user={user} />}
      />
      <Outlet />
    </div>
  );
}
