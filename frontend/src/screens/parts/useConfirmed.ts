import { useEffect, useState } from "react";
import { api } from "../../api/client";
import type { Visit, Suggestion } from "../../api/types";
import { FACTS, findingFor } from "../../labels";

/** Re-ask when history is unavailable. A pending correction can supersede an older confirmation. */
export function useConfirmed(visit: Visit | null) {
  const [latest, setLatest] = useState<Suggestion[]>([]);
  const visitId = visit?.visitId;
  useEffect(() => {
    if (!visitId) return;
    let live = true;
    Promise.resolve().then(() => api.events(visitId, "SUGGESTION")).then((rows) => {
      if (!live) return;
      const events = new Map<string, Suggestion>();
      for (const row of rows as Suggestion[]) {
        if (row.type !== "SUGGESTION" || row.visitId !== visitId) continue;
        const prior = events.get(row.label);
        if (!prior || prior.eventId < row.eventId) events.set(row.label, row);
      }
      setLatest([...events.values()]);
    }).catch(() => {});
    return () => { live = false; };
  }, [visitId]);

  return latest.filter((s) => {
    if (!visit || s.visitId !== visit.visitId || s.status !== "CONFIRMED" || FACTS[s.label]?.by !== "mother") return false;
    const saved = findingFor(visit.findings, s.label);
    return saved?.source === "AGENT_SUGGESTED_CONFIRMED" && saved.value === s.value;
  });
}
