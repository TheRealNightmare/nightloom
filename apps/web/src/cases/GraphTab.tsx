import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useSearchParams } from "react-router";

import type { AgentProposal } from "../api/agent";
import { can } from "../api/cases";
import { RequestAbortedError } from "../api/client";
import {
  createEntity,
  DEFAULT_GRAPH_LIMIT,
  getCaseGraph,
  getSchema,
  type Schema,
} from "../api/graph";
import type { ScanProfile } from "../api/scans";
import { type Job, type ShuttleInfo } from "../api/shuttles";
import { TypeSummary, type GraphSummary } from "../components/SidePanel";
import type { EntityNode, InvestigationGraph } from "../domain/entities";
import { useLiveHint } from "../live/bus";
import { useAuth } from "../auth/context";
import type { FocusRequest } from "../graph/GraphView";
import { isViewMode, MODE_PARAM, storedMode, type ViewMode } from "../graph/mode";
import { useUrlFilters } from "../graph/useUrlFilters";
import { VIEW_PARAM } from "../graph/viewSnapshot";
import { createSchedule, type ScheduleEvery } from "../api/schedules";
import { useCase } from "./caseContext";
import { ENTITY_PARAM } from "./changesText";
import { describeCaseError } from "./errors";
import { Loading } from "./Feedback";
import { AddEntityDialog } from "./graph/AddEntityDialog";
import { AddRelationshipDialog } from "./graph/AddRelationshipDialog";
import { caseLayout } from "./graph/caseLayout";
import { DeleteEntityDialog } from "./graph/DeleteEntityDialog";
import { EntityDetails } from "./graph/EntityDetails";
import { ExportDialog } from "./graph/ExportDialog";
import { FORMAT_LABELS } from "./graph/exportText";
import { CertificateAlerts } from "./graph/CertificateAlerts";
import { ActivityBar } from "./graph/ActivityBar";
import { FirstSteps } from "./graph/FirstSteps";
import { describeJobError } from "./graph/jobText";
import type { StartKind } from "./graph/startText";
import { WhatNext } from "./graph/WhatNext";
import { JobsPanel } from "./graph/JobsPanel";
import {
  toEntityNode,
  toInvestigationGraph,
  toRelationEdge,
  withEntity,
  withoutEntity,
  withRelationship,
} from "./graph/mapping";
import { RunProfile } from "./graph/RunProfile";
import { RunShuttles } from "./graph/RunShuttles";
import { SavedViews } from "./graph/SavedViews";
import { graphSummaryText, readOnlyReason } from "./graph/text";
import { useCaseJobs } from "./graph/useCaseJobs";
import { useCaseRuns, type RunOptions } from "./graph/useCaseRuns";

// sigma and graphology are loaded only when there is a graph to draw.
const GraphView = lazy(() => import("../graph/GraphView"));
// Opened on demand; most visits never do.
const ExtractDialog = lazy(() =>
  import("./graph/ExtractDialog").then((module) => ({ default: module.ExtractDialog })),
);
const ImportDialog = lazy(() =>
  import("./graph/ImportDialog").then((module) => ({ default: module.ImportDialog })),
);
// Comments load with the entity panel, after the graph.
const Comments = lazy(() => import("./graph/Comments"));
const AiPanel = lazy(() => import("./ai/AiPanel").then((module) => ({ default: module.AiPanel })));

/** How long a finished job's results stay highlighted in the graph. */
export const PULSE_MS = 4000;

type Load =
  | { kind: "loading" }
  | { kind: "error"; message: string }
  | { kind: "ready"; schema: Schema; data: InvestigationGraph; truncated: boolean };

type Dialog =
  | { kind: "add_entity" }
  | { kind: "extract" }
  | { kind: "import_stix" }
  | { kind: "add_relationship" }
  | { kind: "delete"; entity: EntityNode }
  | { kind: "export" }
  | null;

function CaseOverview({ summary }: { summary: GraphSummary }) {
  return (
    <>
      <h2 className="panel__title">Case graph</h2>
      <TypeSummary types={summary.types} />
      <p className="panel__hint">
        Click an entity to see its key, provenance and connections, or find one with the search box.
      </p>
    </>
  );
}

const overview = (summary: GraphSummary) => <CaseOverview summary={summary} />;

/** How long after a live graph change the graph is loaded again. */
const LIVE_RELOAD_MS = 800;

/** A case's graph: what the API returns, never demo data. Editors add and delete by hand. */
export function GraphTab() {
  const { case: current } = useCase();
  const caseId = current.id;
  const [load, setLoad] = useState<Load>({ kind: "loading" });
  const [generation, setGeneration] = useState(0);
  const [dialog, setDialog] = useState<Dialog>(null);
  const [focus, setFocus] = useState<FocusRequest | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [revision, setRevision] = useState(0);
  const [notice, setNotice] = useState<string | null>(null);
  const [jobsOpen, setJobsOpen] = useState(false);
  const [aiOpen, setAiOpen] = useState(false);
  const [pulse, setPulse] = useState<ReadonlySet<string> | null>(null);
  // Filters live in the query string: shareable, and they survive a reload.
  const [filters, updateFilters] = useUrlFilters();
  const layout = useMemo(() => caseLayout(caseId), [caseId]);
  // `?view=<id>` opens a saved view; it is taken out of the URL once applied.
  const [params, setParams] = useSearchParams();
  const deepLinkId = params.get(VIEW_PARAM);
  const takeDeepLink = useCallback(() => {
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        next.delete(VIEW_PARAM);
        return next;
      },
      { replace: true },
    );
  }, [setParams]);
  // `?entity=<key>` (from the Changes tab) selects that entity once the graph is
  // loaded, and is taken out of the URL like a saved view's.
  const entityLink = params.get(ENTITY_PARAM);
  const entityFound =
    entityLink === null || load.kind !== "ready"
      ? null
      : load.data.nodes.some((node) => node.id === entityLink);
  const [linkHandled, setLinkHandled] = useState<string | null>(null);
  if (entityLink !== null && entityFound !== null && linkHandled !== entityLink) {
    // Adjusting state while rendering (not in an effect): once per link.
    setLinkHandled(entityLink);
    if (entityFound) setFocus({ id: entityLink });
    else setNotice("That entity is not in the graph any more, or not among what was loaded.");
  }
  useEffect(() => {
    if (entityLink === null || entityFound === null) return;
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        next.delete(ENTITY_PARAM);
        return next;
      },
      { replace: true },
    );
  }, [entityLink, entityFound, setParams]);
  // 2D or 3D: in the URL (shareable), else the remembered choice.
  const modeParam = params.get(MODE_PARAM);
  const mode: ViewMode = isViewMode(modeParam) ? modeParam : storedMode();
  const changeMode = useCallback(
    (next: ViewMode) => {
      setParams(
        (current) => {
          const updated = new URLSearchParams(current);
          updated.set(MODE_PARAM, next);
          return updated;
        },
        { replace: true },
      );
    },
    [setParams],
  );
  const { state: auth } = useAuth();
  const userId = auth.status === "signed_in" ? auth.user.id : null;

  // A finished job may have changed the graph: load it again (the view syncs
  // incrementally), and highlight what a successful job created or updated.
  const onJobFinished = useCallback(
    (job: Job) => {
      const { stats } = job;
      const changed =
        stats.entities_created +
          stats.entities_updated +
          stats.relationships_created +
          stats.relationships_updated >
        0;
      if (!changed) return;
      getCaseGraph(caseId, { limit: DEFAULT_GRAPH_LIMIT }).then(
        (graph) => {
          setLoad((previous) =>
            previous.kind === "ready"
              ? { ...previous, data: toInvestigationGraph(graph), truncated: graph.truncated }
              : previous,
          );
          setRevision((n) => n + 1);
          if (job.status === "succeeded" && stats.entities_touched.length > 0) {
            setPulse(new Set(stats.entities_touched));
          }
        },
        () => {
          setNotice("A job finished, but the graph could not be reloaded. Reload the page.");
        },
      );
    },
    [caseId],
  );
  // Someone else (or a Shuttle) changed the graph: load it again, a moment
  // later so a burst of changes is one reload. Your own changes are already shown.
  const liveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useLiveHint((hint) => {
    if (hint.kind !== "graph" && hint.kind !== "resync") return;
    if (hint.by !== null && hint.by === userId) return;
    if (liveTimer.current !== null) return;
    liveTimer.current = setTimeout(() => {
      liveTimer.current = null;
      getCaseGraph(caseId, { limit: DEFAULT_GRAPH_LIMIT }).then(
        (graph) => {
          setLoad((previous) =>
            previous.kind === "ready"
              ? { ...previous, data: toInvestigationGraph(graph), truncated: graph.truncated }
              : previous,
          );
          setRevision((n) => n + 1);
        },
        () => {
          // The next change, or a reload, tries again.
        },
      );
    }, LIVE_RELOAD_MS);
  });
  useEffect(
    () => () => {
      if (liveTimer.current !== null) clearTimeout(liveTimer.current);
    },
    [],
  );
  const jobs = useCaseJobs(caseId, onJobFinished);
  const { start: startJob } = jobs;
  const runs = useCaseRuns(caseId, jobs.refresh);
  const { start: startRun } = runs;

  useEffect(() => {
    if (pulse === null) return;
    const timer = setTimeout(() => {
      setPulse(null);
    }, PULSE_MS);
    return () => {
      clearTimeout(timer);
    };
  }, [pulse]);

  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      getCaseGraph(caseId, { limit: DEFAULT_GRAPH_LIMIT }, { signal: controller.signal }),
      getSchema(),
    ]).then(
      ([graph, schema]) => {
        setLoad({
          kind: "ready",
          schema,
          data: toInvestigationGraph(graph),
          truncated: graph.truncated,
        });
      },
      (caught: unknown) => {
        if (caught instanceof RequestAbortedError) return;
        setLoad({ kind: "error", message: describeCaseError(caught) });
      },
    );
    return () => {
      controller.abort();
    };
  }, [caseId, generation]);

  const update = useCallback((change: (data: InvestigationGraph) => InvestigationGraph) => {
    setLoad((previous) =>
      previous.kind === "ready" ? { ...previous, data: change(previous.data) } : previous,
    );
    setRevision((n) => n + 1);
  }, []);

  const closeDialog = useCallback(() => {
    setDialog(null);
  }, []);

  const reason = readOnlyReason(current);
  const canEdit = reason === null;
  // A case can be closed (or a role changed) while a dialog is open. Anyone may export.
  const openDialog = canEdit || dialog?.kind === "export" ? dialog : null;

  const allowPersonEntities = current.allow_person_entities;
  const allowAutoPivot = current.allow_auto_pivot;
  const runShuttle = useCallback(
    async (shuttle: ShuttleInfo, entity: EntityNode, options: { fresh?: boolean } = {}) => {
      const job = await startJob(shuttle.name, entity.id, options);
      setJobsOpen(true);
      return job;
    },
    [startJob],
  );
  const runProfile = useCallback(
    async (profile: { id: string }, entityKeys: string[], options: RunOptions = {}) => {
      const run = await startRun(profile.id, entityKeys, options);
      setJobsOpen(true);
      return run;
    },
    [startRun],
  );
  // The first steps of an empty case: add what the person knows and, if asked, look it up.
  const startCase = useCallback(
    async (value: string, type: StartKind, profile: ScanProfile | null) => {
      const created = await createEntity(caseId, { type, value, note: null });
      setNotice(null);
      if (profile !== null) {
        try {
          await runProfile(profile, [created.key]);
        } catch (caught) {
          setNotice(
            `“${created.value}” was added, but looking it up did not start: ${describeJobError(caught)}`,
          );
        }
      }
      update((previous) => withEntity(previous, toEntityNode(created)));
      setFocus({ id: created.key });
    },
    [caseId, runProfile, update],
  );
  // Owners of an open case may also repeat a profile run (scheduled monitoring).
  const canSchedule = can(current.my_role, "manage") && current.status === "open";
  const scheduleProfile = useMemo(
    () =>
      canSchedule
        ? (profile: ScanProfile, entityKeys: string[], every: ScheduleEvery) =>
            createSchedule(caseId, { profile_id: profile.id, entity_keys: entityKeys, every })
        : undefined,
    [canSchedule, caseId],
  );
  // Runs a cached job's Shuttle again on the same entity, asking the source.
  const runFresh = useCallback(
    (job: Job) => startJob(job.shuttle_name, job.input_key, { fresh: true }),
    [startJob],
  );

  const renderEntity = useMemo(() => {
    if (load.kind !== "ready") return undefined;
    const { schema } = load;
    return (entity: EntityNode) => (
      <EntityDetails
        caseId={caseId}
        schema={schema}
        entity={entity}
        revision={revision}
        canEdit={canEdit}
        onDelete={(target) => {
          setDialog({ kind: "delete", entity: target });
        }}
        onFocusEntity={(key) => {
          setFocus({ id: key });
        }}
        next={canEdit ? <WhatNext entity={entity} onRun={runProfile} /> : undefined}
      >
        {canEdit && (
          <RunProfile
            entities={[entity]}
            onRun={runProfile}
            allowPivot={allowAutoPivot}
            onSchedule={scheduleProfile}
          />
        )}
        {canEdit && (
          <RunShuttles
            entity={entity}
            allowPersonEntities={allowPersonEntities}
            onRun={runShuttle}
          />
        )}
        <Suspense fallback={null}>
          <Comments key={entity.id} caseId={caseId} entityKey={entity.id} canEdit={canEdit} />
        </Suspense>
      </EntityDetails>
    );
  }, [
    load,
    caseId,
    revision,
    canEdit,
    allowPersonEntities,
    allowAutoPivot,
    runShuttle,
    runProfile,
    scheduleProfile,
  ]);
  const renderSelection = useMemo(
    () =>
      canEdit
        ? (entities: readonly EntityNode[]) => (
            <RunProfile
              entities={entities}
              onRun={runProfile}
              allowPivot={allowAutoPivot}
              onSchedule={scheduleProfile}
            />
          )
        : undefined,
    [canEdit, allowAutoPivot, runProfile, scheduleProfile],
  );

  if (load.kind === "loading") return <Loading label="Loading graph…" />;
  if (load.kind === "error") {
    return (
      <div className="graph-error">
        <p className="form-error" role="alert">
          {load.message}
        </p>
        <button
          type="button"
          className="button"
          onClick={() => {
            setLoad({ kind: "loading" });
            setGeneration((n) => n + 1);
          }}
        >
          Try again
        </button>
      </div>
    );
  }

  const { data, schema, truncated } = load;
  const empty = data.nodes.length === 0;
  const entityIds = new Set(data.nodes.map((node) => node.id));
  const savedViews = (
    <SavedViews
      caseId={caseId}
      canSave={canEdit}
      isOwner={current.my_role === "owner"}
      userId={userId}
      hasEntity={(id) => entityIds.has(id)}
      deepLinkId={deepLinkId}
      onDeepLinkTaken={takeDeepLink}
    />
  );

  const summaryText = (
    <p className="case-graph__summary" role="status" aria-live="polite">
      {graphSummaryText(data.nodes.length, data.edges.length)}
    </p>
  );
  const jobsButton = (
    <button
      type="button"
      className="button"
      aria-expanded={jobsOpen}
      aria-controls="case-jobs"
      onClick={() => {
        setJobsOpen((open) => !open);
      }}
    >
      Jobs
      {jobs.activeCount > 0 && (
        <span className="count-badge" aria-label={`${String(jobs.activeCount)} active`}>
          {jobs.activeCount}
        </span>
      )}
    </button>
  );
  const aiButton = (
    <button
      type="button"
      className="button"
      aria-expanded={aiOpen}
      aria-controls="case-ai"
      onClick={() => {
        setAiOpen((open) => !open);
      }}
    >
      AI
    </button>
  );
  // An agent's proposal, approved: the ordinary jobs (one per entity) or a profile run.
  const runProposal = async (proposal: AgentProposal) => {
    if (proposal.kind === "profile") {
      await startRun(proposal.name, proposal.entities);
    } else {
      for (const key of proposal.entities) await startJob(proposal.name, key);
    }
    setJobsOpen(true);
  };
  const addEntityButton = canEdit && (
    <button
      type="button"
      className="button button--primary"
      onClick={() => {
        setNotice(null);
        setDialog({ kind: "add_entity" });
      }}
    >
      Add entity
    </button>
  );
  // Used less often: in the graph toolbar's second row ("More").
  const moreActions = !empty && (
    <>
      {jobsButton}
      <button
        type="button"
        className="button"
        onClick={() => {
          setNotice(null);
          setDialog({ kind: "export" });
        }}
      >
        Export
      </button>
      {canEdit && (
        <button
          type="button"
          className="button"
          onClick={() => {
            setNotice(null);
            setDialog({ kind: "extract" });
          }}
        >
          Find entities in text
        </button>
      )}
      {canEdit && (
        <button
          type="button"
          className="button"
          onClick={() => {
            setNotice(null);
            setDialog({ kind: "import_stix" });
          }}
        >
          Import STIX bundle
        </button>
      )}
      {canEdit && (
        <button
          type="button"
          className="button"
          disabled={data.nodes.length < 2}
          title={data.nodes.length < 2 ? "Add at least two entities first." : undefined}
          onClick={() => {
            setNotice(null);
            setDialog({ kind: "add_relationship" });
          }}
        >
          Add relationship
        </button>
      )}
    </>
  );
  const canCancel = can(current.my_role, "run_shuttles");

  return (
    <section className="case-graph" aria-label="Case graph">
      {/* With a graph, the summary and actions sit in the graph's toolbar. */}
      {empty && (
        <div className="case-graph__bar">
          {summaryText}
          <div className="button-row case-graph__actions">{jobsButton}</div>
        </div>
      )}
      {reason !== null && <p className="case-graph__readonly">{reason}</p>}
      {truncated && (
        <p className="warning case-graph__truncated" role="status">
          This graph is larger than one view can show: only the first{" "}
          {DEFAULT_GRAPH_LIMIT.toLocaleString("en")} entities (ordered by key) and at most five
          relationships per entity are drawn.
        </p>
      )}
      {notice !== null && (
        <p className="notice" role="status">
          {notice}
        </p>
      )}
      <ActivityBar
        jobs={jobs.jobs}
        runs={runs.runs}
        canCancel={canCancel}
        onCancel={jobs.cancel}
        jobsOpen={jobsOpen}
        onToggleJobs={() => {
          setJobsOpen((open) => !open);
        }}
        changesHref={`/cases/${encodeURIComponent(caseId)}/changes?range=24h`}
      />
      <CertificateAlerts
        caseId={caseId}
        canAcknowledge={canCancel}
        onShow={(keys) => {
          setPulse(new Set(keys));
        }}
      />
      {jobsOpen && (
        <div id="case-jobs">
          <JobsPanel
            jobs={jobs.jobs}
            loading={jobs.loading}
            error={jobs.error}
            hasMore={jobs.hasMore}
            loadingMore={jobs.loadingMore}
            // Editors and owners may cancel, also while the case is closed.
            canCancel={canCancel}
            onCancel={jobs.cancel}
            runs={runs.runs}
            onCancelRun={runs.cancel}
            // Running again needs an open case, like any new job.
            {...(canEdit ? { onRunFresh: runFresh } : {})}
            onLoadMore={jobs.loadMore}
            onClose={() => {
              setJobsOpen(false);
            }}
          />
        </div>
      )}

      {aiOpen && !empty && (
        <div id="case-ai">
          <Suspense fallback={<Loading label="Loading AI…" />}>
            <AiPanel
              caseId={caseId}
              canRequest={can(current.my_role, "run_shuttles")}
              localOnly={current.ai_local_only}
              onRun={runProposal}
              onClose={() => {
                setAiOpen(false);
              }}
            />
          </Suspense>
        </div>
      )}

      {empty ? (
        <FirstSteps
          canEdit={canEdit}
          allowPersonEntities={allowPersonEntities}
          onStart={startCase}
          onMoreTypes={() => {
            setNotice(null);
            setDialog({ kind: "add_entity" });
          }}
          onPasteText={() => {
            setNotice(null);
            setDialog({ kind: "extract" });
          }}
        />
      ) : (
        <Suspense fallback={<Loading label="Loading graph view…" />}>
          <GraphView
            // One graph, and one set of pins, per case.
            key={caseId}
            className="workspace--case"
            data={data}
            overview={overview}
            {...(renderEntity ? { renderEntity } : {})}
            {...(renderSelection ? { renderSelection } : {})}
            focus={focus}
            onSelectionChange={setSelectedId}
            {...(pulse ? { pulse } : {})}
            filters={filters}
            onFiltersChange={updateFilters}
            layout={layout}
            savedViews={savedViews}
            mode={mode}
            onModeChange={changeMode}
            grades={schema.admiralty}
            toolbar={
              <>
                {summaryText}
                <div className="button-row case-graph__actions">
                  {aiButton}
                  {addEntityButton}
                </div>
              </>
            }
            moreTools={moreActions}
          />
        </Suspense>
      )}

      {openDialog?.kind === "add_entity" && (
        <AddEntityDialog
          caseId={caseId}
          schema={schema}
          allowPersonEntities={current.allow_person_entities}
          onCancel={closeDialog}
          onCreated={(created) => {
            const existed = data.nodes.some((node) => node.id === created.key);
            update((previous) => withEntity(previous, toEntityNode(created)));
            setDialog(null);
            setNotice(
              existed
                ? `“${created.value}” was already in this case; your observation was added to it.`
                : null,
            );
            setFocus({ id: created.key });
          }}
        />
      )}
      {openDialog?.kind === "extract" && (
        <Suspense fallback={null}>
          <ExtractDialog
            caseId={caseId}
            allowPersonEntities={current.allow_person_entities}
            localOnly={current.ai_local_only}
            onCancel={closeDialog}
            knownKeys={new Set(data.nodes.map((node) => node.id))}
            onAdded={(entities, message) => {
              update((previous) =>
                entities.reduce(
                  (graph, entity) => withEntity(graph, toEntityNode(entity)),
                  previous,
                ),
              );
              setDialog(null);
              setNotice(message);
              const first = entities[0];
              if (first !== undefined) setFocus({ id: first.key });
            }}
          />
        </Suspense>
      )}
      {openDialog?.kind === "import_stix" && (
        <Suspense fallback={null}>
          <ImportDialog
            caseId={caseId}
            onCancel={closeDialog}
            knownKeys={new Set(data.nodes.map((node) => node.id))}
            onImported={(_imported, message, chosen) => {
              setDialog(null);
              setNotice(message);
              getCaseGraph(caseId, { limit: DEFAULT_GRAPH_LIMIT }).then(
                (graph) => {
                  setLoad((previous) =>
                    previous.kind === "ready"
                      ? {
                          ...previous,
                          data: toInvestigationGraph(graph),
                          truncated: graph.truncated,
                        }
                      : previous,
                  );
                  setRevision((n) => n + 1);
                  setPulse(new Set(graph.nodes.map((n) => n.key).filter((k) => chosen.has(k))));
                },
                () => {
                  setNotice(`${message} The graph could not be reloaded. Reload the page.`);
                },
              );
            }}
          />
        </Suspense>
      )}
      {openDialog?.kind === "add_relationship" && (
        <AddRelationshipDialog
          caseId={caseId}
          schema={schema}
          nodes={data.nodes}
          initialSource={selectedId}
          onCancel={closeDialog}
          onCreated={(created) => {
            update((previous) => withRelationship(previous, toRelationEdge(created)));
            setDialog(null);
          }}
        />
      )}
      {openDialog?.kind === "export" && (
        <ExportDialog
          caseId={caseId}
          canIncludePersonData={can(current.my_role, "export_person_data")}
          onClose={closeDialog}
          onStarted={(format) => {
            setDialog(null);
            setNotice(
              format === "pdf"
                ? "Your PDF report is downloading."
                : `Your ${FORMAT_LABELS[format].label} export is downloading.`,
            );
          }}
        />
      )}
      {openDialog?.kind === "delete" && (
        <DeleteEntityDialog
          caseId={caseId}
          entity={openDialog.entity}
          onCancel={closeDialog}
          onDeleted={(id) => {
            update((previous) => withoutEntity(previous, id));
            setDialog(null);
          }}
        />
      )}
    </section>
  );
}
