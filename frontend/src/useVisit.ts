import { useCallback, useEffect, useMemo, useState } from "react";
import { useLocation, useParams } from "react-router-dom";
import { api, ApiError } from "./api/client";
import type { Child, FindingSource, Visit } from "./api/types";
import { changeDraft, currentDrafts, rememberVisit, useDrafts } from "./drafts";
import { conflicts, finished, newDraft, preview, reconcile } from "./visitSync";
import { findingFor } from "./labels";
import { useLang } from "./i18n";

const networkError = (e:unknown) => e instanceof ApiError && (e.status === 0 || e.status >= 500);
const sessions = new WeakMap<object,Map<string,Promise<Visit>>>();

export function useVisit() {
  const { visitId = "" } = useParams();
  const { lang } = useLang();
  const { store, drafts, ready } = useDrafts();
  const [remote, setVisit] = useState<Visit | null>(null);
  const [child, setChild] = useState<Child | null>(null);
  const [error, setError] = useState<unknown>(null);
  const draft = drafts[visitId];
  const editing = /\/(exam|review)(\/|$)/.test(useLocation().pathname);
  const denied = error instanceof ApiError && [401,403,404].includes(error.status);
  const visit = useMemo(() => {
    if (denied) return null;
    const current = remote?.visitId === visitId ? remote : null;
    if (editing && draft && !finished(draft.base) && !(current && finished(current))) return preview(draft);
    return current;
  },[denied, editing, draft, remote, visitId]);
  const reload = useCallback(async () => {
    try {
      const v = await api.getVisit(visitId);
      if (currentDrafts().store !== store) return null;
      if (v.visitId !== visitId) throw Error("Visit mismatch");
      setVisit(v);
      setError(null);
      if (store && v.workerId) await rememberVisit(v).catch(()=>{});
      return v;
    } catch (e) {
      if (!editing || !networkError(e) || !currentDrafts().drafts[visitId]) setError(e);
      return null;
    }
  }, [visitId,store,editing]);

  useEffect(() => {
    let active = true;
    if (ready) void reload().then(async v => {
      if (!active || !v) return;
      try {
        const c = await api.getChild(v.childId);
        if (active) setChild(c);
      } catch(e) { if (active && !networkError(e)) setError(e); }
    });
    return ()=>{ active=false; };
  }, [reload,ready]);

  const conflictMessage = lang === "hi" ? "बदले हुए जवाबों की समीक्षा करें।" : "Review conflicting answers before syncing.";
  const sync = useCallback(async (assessing = false):Promise<Visit> => {
    if (!visit) throw Error("No visit");
    if (!store) return visit;
    if (assessing && currentDrafts().replies[visitId]?.trim()) {
      throw Error(lang === "hi" ? "बातचीत में बचा जवाब भेजें या हटाएँ।" : "Send or discard the unsent reply first.");
    }
    const syncing = sessions.get(store) ?? new Map<string,Promise<Visit>>();
    sessions.set(store,syncing);
    const existing = syncing.get(visitId);
    if (existing) return existing;
    const send = async () => {
      for (;;) {
        if (currentDrafts().store !== store) throw Error("Session ended");
        const d = currentDrafts().drafts[visitId];
        if (!d || finished(d.base) || conflicts(d).length) throw Error(conflictMessage);
        const field = Object.keys(d.edits)[0];
        if (!field) return d.base;
        const {value,source} = d.edits[field];
        try {
          const saved = await api.setFinding(visitId,field,value,source,d.base.version);
          if (currentDrafts().store !== store) throw Error("Session ended");
          if (saved.visitId !== visitId || saved.childId !== d.base.childId || saved.version <= d.base.version) {
            throw Error(conflictMessage);
          }
          const confirmed = findingFor(saved.findings,field);
          if (confirmed?.value !== value || confirmed.source !== source) throw Error(conflictMessage);
          await changeDraft(visitId, old => {
            if (!old) return;
            const updated = reconcile(old,saved);
            if (updated.edits[field] && updated.base.version === saved.version) {
              updated.edits[field] = {...updated.edits[field], before:confirmed};
            }
            return updated;
          }).catch(()=>{});
        } catch (e) {
          if (e instanceof ApiError && e.status === 409) {
            await reload();
            throw Error(conflictMessage);
          }
          throw e;
        }
      }
    };
    const next = send().finally(()=>syncing.delete(visitId));
    syncing.set(visitId,next);
    return next;
  },[visit,visitId,store,conflictMessage,reload,lang]);

  const saveFinding = useCallback(async (field:string,value:number|boolean,source:FindingSource) => {
    if (!visit || finished(visit) || currentDrafts().store !== store) throw Error(conflictMessage);
    if (!store) return api.setFinding(visitId,field,value,source,visit.version);
    let persisted = true;
    await changeDraft(visitId, old => {
      const d = old ?? newDraft(visit);
      if (finished(d.base)) throw Error(conflictMessage);
      const edit = {value,source,before:findingFor(d.base.findings,field)};
      return {...d,edits:{...d.edits,[field]:edit}};
    }).catch(e=>{
      if (!currentDrafts().failed) throw e;
      persisted = false;
    });
    try { return await sync(); }
    catch (e) {
      const local = currentDrafts().drafts[visitId];
      if (persisted && local && networkError(e)) return preview(local);
      throw e;
    }
  },[visit,visitId,store,sync,conflictMessage]);

  return { visitId, visit, setVisit, child:child?.childId === visit?.childId ? child : null, error, reload, saveFinding, sync };
}

export function childName(child: Child | null, lang: "hi" | "en"): string {
  if (!child) return "";
  return lang === "hi" ? (child.nameHi ?? child.name) : child.name;
}
