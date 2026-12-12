/**
 * "Used this month" on the AI providers page: the signed-in user's own AI
 * requests since the start of the month (UTC), by feature and model, so they
 * can compare with their provider's bill. Shows nothing until it has loaded.
 */
import { useEffect, useId, useState } from "react";

import { getAiUsage, type AiUsage as Usage } from "../api/aiSummaries";
import { usageRowText, USAGE_NONE } from "./aiText";

export function AiUsage() {
  const titleId = useId();
  const [usage, setUsage] = useState<Usage | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    getAiUsage({ signal: controller.signal }).then(setUsage, () => {
      // Usage is a convenience: without it the page still works.
    });
    return () => {
      controller.abort();
    };
  }, []);

  if (usage === null) return null;
  return (
    <section className="ai-usage" aria-labelledby={titleId}>
      <h2 id={titleId} className="section__title">
        Used this month
      </h2>
      {usage.items.length === 0 ? (
        <p className="section__hint">{USAGE_NONE}</p>
      ) : (
        <ul className="ai-usage__list">
          {usage.items.map((row) => (
            <li key={`${row.feature}-${row.preset}-${row.model}`}>{usageRowText(row)}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
