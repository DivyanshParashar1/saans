import type { Visit, FindingSource, Measured } from "./api/types";
import { findingFor, FACTS } from "./labels";

export type Edit = { value: number | boolean; source: FindingSource; before?: Measured };
export type Draft = { base: Visit; edits: Record<string, Edit>; reply: string; updated: number };
export const finished = (v: Visit) => ["ABANDONED","CLOSED","ASSESSED"].includes(v.status);
export const pending = (d: Draft) => !!d.reply.trim() || Object.keys(d.edits).length > 0;
export function newDraft(base: Visit): Draft {
  return { base, edits:{}, reply:"", updated:Date.now() };
}
function same(a?: Measured, b?: Measured) {
  return a?.value === b?.value && a?.source === b?.source;
}
export function conflicts(d: Draft) {
  return Object.keys(d.edits).filter(field => {
    const server = findingFor(d.base.findings, field);
    const edit = d.edits[field];
    return finished(d.base) || (!same(server, edit.before) && !same(server, edit));
  });
}
export function reconcile(d: Draft, server: Visit) {
  if (server.visitId !== d.base.visitId || server.childId !== d.base.childId) throw Error("Visit mismatch");
  if (server.version < d.base.version) return d;
  const edits = {...d.edits};
  for (const field of Object.keys(edits)) {
    if (same(findingFor(server.findings,field), edits[field])) delete edits[field];
  }
  return {...d, base:server, edits};
}
export function preview(d: Draft): Visit {
  if (finished(d.base)) return d.base;
  const visit = structuredClone(d.base);
  for (const [field, edit] of Object.entries(d.edits)) {
    if (!Object.hasOwn(FACTS,field)) throw Error("Unknown finding");
    const [head, sub] = field.split(".");
    const key = head.replace(/_([a-z])/g, (_, c: string) => c.toUpperCase());
    const row = { value:edit.value, source:edit.source };
    const findings = visit.findings as unknown as Record<string,unknown>;
    if (sub) findings[key] = { ...(findings[key] as object), [sub]:row };
    else findings[key] = row;
  }
  return visit;
}
