import { Navigate, type RouteObject } from "react-router";

import { AuditPage } from "../admin/AuditPage";
import { RequireAdmin } from "../admin/RequireAdmin";
import { UsersPage } from "../admin/UsersPage";
import { AuthGate } from "../auth/AuthGate";
import { ActivityTab } from "../cases/ActivityTab";
import { CaseCreatePage } from "../cases/CaseCreatePage";
import { CaseListPage } from "../cases/CaseListPage";
import { CaseWorkspace } from "../cases/CaseWorkspace";
import { GraphTab } from "../cases/GraphTab";
import { MembersTab } from "../cases/MembersTab";
import { Splash } from "../components/Splash";
import { NotFoundPage } from "./NotFoundPage";

/**
 * Every route sits under {@link AuthGate}, so a signed-out visitor sees the
 * sign-in screen at whatever URL they opened and stays on it after signing in.
 */
export const routes: RouteObject[] = [
  {
    element: <AuthGate />,
    children: [
      { index: true, element: <Navigate to="/cases" replace /> },
      { path: "cases", element: <CaseListPage /> },
      { path: "cases/new", element: <CaseCreatePage /> },
      {
        path: "cases/:caseId",
        element: <CaseWorkspace />,
        children: [
          { index: true, element: <Navigate to="graph" replace /> },
          { path: "graph", element: <GraphTab /> },
          {
            path: "changes",
            // Loaded on demand, outside the sign-in bundle.
            lazy: async () => ({
              Component: (await import("../cases/ChangesTab")).ChangesTab,
            }),
            hydrateFallbackElement: <Splash />,
          },
          {
            path: "evidence",
            // Loaded on demand, outside the sign-in bundle.
            lazy: async () => ({
              Component: (await import("../cases/EvidenceTab")).EvidenceTab,
            }),
            hydrateFallbackElement: <Splash />,
          },
          { path: "members", element: <MembersTab /> },
          { path: "activity", element: <ActivityTab /> },
          {
            path: "settings",
            // Owners only: loaded on demand, outside the sign-in bundle.
            lazy: async () => ({
              Component: (await import("../cases/SettingsTab")).SettingsTab,
            }),
            hydrateFallbackElement: <Splash />,
          },
          { path: "*", element: <NotFoundPage embedded /> },
        ],
      },
      {
        path: "mentions",
        // Your mentions inbox: loaded on demand.
        lazy: async () => ({
          Component: (await import("../mentions/MentionsPage")).MentionsPage,
        }),
        hydrateFallbackElement: <Splash />,
      },
      {
        path: "patterns",
        // Playbooks of Shuttle steps: loaded on demand.
        lazy: async () => ({
          Component: (await import("../patterns/PatternsPage")).PatternsPage,
        }),
        hydrateFallbackElement: <Splash />,
      },
      {
        path: "account/tokens",
        // The user's API tokens for the browser extension: loaded on demand.
        lazy: async () => ({
          Component: (await import("../account/ApiTokensPage")).ApiTokensPage,
        }),
        hydrateFallbackElement: <Splash />,
      },
      {
        path: "account/ai",
        // The user's own AI providers: loaded on demand.
        lazy: async () => ({
          Component: (await import("../account/AiProvidersPage")).AiProvidersPage,
        }),
        hydrateFallbackElement: <Splash />,
      },
      {
        // Global admins only; everyone else gets "Page not found".
        path: "admin",
        element: <RequireAdmin />,
        children: [
          { index: true, element: <Navigate to="users" replace /> },
          { path: "users", element: <UsersPage /> },
          { path: "audit", element: <AuditPage /> },
          {
            path: "profiles",
            lazy: async () => ({
              Component: (await import("../admin/ProfilesPage")).ProfilesPage,
            }),
            hydrateFallbackElement: <Splash />,
          },
          {
            path: "misp",
            lazy: async () => ({
              Component: (await import("../admin/MispPage")).MispPage,
            }),
            hydrateFallbackElement: <Splash />,
          },
          {
            path: "opencti",
            lazy: async () => ({
              Component: (await import("../admin/OpenctiPage")).OpenctiPage,
            }),
            hydrateFallbackElement: <Splash />,
          },
          {
            path: "shuttles",
            lazy: async () => ({
              Component: (await import("../admin/ShuttlesPage")).ShuttlesPage,
            }),
            hydrateFallbackElement: <Splash />,
          },
          {
            path: "result-cache",
            // Rarely opened: loaded on demand, outside the main bundle.
            lazy: async () => ({
              Component: (await import("../admin/ResultCachePage")).ResultCachePage,
            }),
            hydrateFallbackElement: <Splash />,
          },
          { path: "*", element: <NotFoundPage /> },
        ],
      },
      {
        path: "demo",
        // Loaded on demand: sigma and graphology are most of the bundle.
        lazy: async () => ({ Component: (await import("../demo/DemoPage")).DemoPage }),
        hydrateFallbackElement: <Splash />,
      },
      { path: "*", element: <NotFoundPage /> },
    ],
  },
];
