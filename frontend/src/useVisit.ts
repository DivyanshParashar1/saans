// Load one visit by the :visitId route param; screens call reload()/setVisit() after each change.
import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api } from "./api/client";
import type { Child, Visit } from "./api/types";

export function useVisit() {
  const { visitId = "" } = useParams();
  const [visit, setVisit] = useState<Visit | null>(null);
  const [child, setChild] = useState<Child | null>(null);
  const [error, setError] = useState<unknown>(null);

  const reload = useCallback(async () => {
    try {
      const v = await api.getVisit(visitId);
      setVisit(v);
      setError(null);
      return v;
    } catch (e) {
      setError(e);
      return null;
    }
  }, [visitId]);

  useEffect(() => {
    reload().then((v) => v && api.getChild(v.childId).then(setChild, setError));
  }, [reload]);

  return { visitId, visit, setVisit, child, error, reload };
}

/** Child's display name in the current language. */
export function childName(child: Child | null, lang: "hi" | "en"): string {
  if (!child) return "";
  return lang === "hi" ? (child.nameHi ?? child.name) : child.name;
}
