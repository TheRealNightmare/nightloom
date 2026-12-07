import { useState } from "react";

import type { ScanProfile, ScanRun } from "../../api/scans";
import type { EntityNode } from "../../domain/entities";
import { describeJobError } from "./jobText";
import { lookupProfile, sourcesText } from "./startText";
import type { RunOptions } from "./useCaseRuns";
import { useProfiles } from "./useProfiles";

export interface WhatNextProps {
  entity: EntityNode;
  onRun: (profile: ScanProfile, entityKeys: string[], options: RunOptions) => Promise<ScanRun>;
}

/**
 * The first card in a selected entity's side panel for editors: the one
 * obvious next step (look it up with the matching built-in profile), with
 * the profiles and single sources still below for more control.
 */
export function WhatNext({ entity, onRun }: WhatNextProps) {
  const profiles = useProfiles();
  const [busy, setBusy] = useState(false);
  const [started, setStarted] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  // A new entity starts afresh.
  const [shownFor, setShownFor] = useState(entity.id);
  if (shownFor !== entity.id) {
    setShownFor(entity.id);
    setStarted(null);
    setError(null);
  }
  const profile = profiles === null ? null : lookupProfile(entity.type, profiles);

  const run = (chosen: ScanProfile) => {
    setBusy(true);
    setError(null);
    onRun(chosen, [entity.id], {}).then(
      () => {
        setBusy(false);
        setStarted(`Started “${chosen.name}”. Its progress shows above the graph.`);
      },
      (caught: unknown) => {
        setBusy(false);
        setError(describeJobError(caught));
      },
    );
  };

  return (
    <section className="what-next" aria-label="What next?">
      <h3 className="what-next__title">What next?</h3>
      {profile !== null && (
        <button
          type="button"
          className="button button--primary what-next__main"
          disabled={busy}
          onClick={() => {
            run(profile);
          }}
        >
          <span className="what-next__action">{busy ? "Starting…" : "Look it up"}</span>
          <span className="what-next__detail">
            Runs “{profile.name}”, which asks {sourcesText(profile)}.
          </span>
        </button>
      )}
      <p className="what-next__hint">
        {profile !== null
          ? "Or choose a profile, or a single source, below."
          : "Choose a profile, or a single source, below to look it up."}
      </p>
      {started !== null && (
        <p className="what-next__status" role="status">
          {started}
        </p>
      )}
      {error !== null && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
