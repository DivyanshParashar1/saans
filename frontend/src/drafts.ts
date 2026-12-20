import { useCallback, useSyncExternalStore } from "react";
import { exclusive, vault } from "./vault";
import { conflicts, finished, newDraft, pending, preview, reconcile, type Draft } from "./visitSync";
import type {Visit} from "./api/types";

type Store = ReturnType<typeof vault>;
type State = { store?: Store; ready:boolean; drafts:Record<string,Draft>; replies:Record<string,string>;
  broken:string[]; failed:boolean; writing:number };
const empty = ():State => ({ready:true,drafts:{},replies:{},broken:[],failed:false,writing:0});
let state = empty();
const listeners = new Set<()=>void>();
function update(patch:Partial<State>) {
  state = {...state,...patch};
  listeners.forEach(f=>f());
}
export const currentDrafts = () => state;
export const useDrafts = () => useSyncExternalStore(fn => {
  listeners.add(fn);
  return () => { listeners.delete(fn); };
},currentDrafts);

export async function openDrafts(worker?:string) {
  if (!worker) { update({...empty(),store:undefined}); return; }
  const store = vault(worker);
  update({...empty(),store,ready:false});
  const drafts:Record<string,Draft> = {};
  const replies:Record<string,string> = {};
  const broken:string[] = [];
  try {
    await exclusive(async () => {
      for (const key of await store.names()) {
        if (!key.startsWith("visit/")) continue;
        const id = key.slice(6);
        try {
          const draft = await store.read<Draft>(key);
          if (!draft || draft.base.visitId !== id || !draft.base.findings || typeof draft.reply !== "string") throw Error();
          conflicts(draft);
          preview(draft);
          if (!pending(draft) && Date.now()-draft.updated > 86400000) {
            await store.remove(key);
            continue;
          }
          drafts[id] = draft;
          replies[id] = draft.reply;
        } catch { broken.push(id); }
      }
    });
    if (state.store === store) update({drafts,replies,broken,ready:true});
  } catch {
    if (state.store === store) update({ready:true,failed:true});
  }
}

export async function changeDraft(id:string, change:(old?:Draft)=>Draft | undefined, discard=false) {
  const store = state.store;
  if (!store) return;
  if (!state.ready || (!discard && state.broken.includes(id))) throw Error("Draft unavailable");
  const next = change(state.drafts[id]);
  if (!next && !discard) return;
  const drafts = {...state.drafts};
  const replies = {...state.replies};
  if (next) {
    drafts[id] = {...next,updated:Date.now()};
    replies[id] = next.reply;
  } else {
    delete drafts[id];
    delete replies[id];
  }
  update({drafts,replies,writing:state.writing+1});
  try {
    await exclusive(() => next ? store.write("visit/"+id,drafts[id]) : store.remove("visit/"+id));
    if (state.store === store && discard) update({broken:state.broken.filter(key=>key!==id)});
  } catch (e) {
    if (state.store === store) update({failed:true});
    throw e;
  } finally {
    if (state.store === store) update({writing:state.writing-1});
  }
}

export function rememberVisit(visit:Visit) {
  const id = visit.visitId;
  const reply = state.replies[id] ?? "";
  const existing = state.drafts[id];
  if (existing && (existing.base.childId !== visit.childId || existing.base.version > visit.version)) return Promise.resolve();
  if (finished(visit) && (!existing || !pending(existing))) {
    return existing ? changeDraft(id,()=>undefined,true) : Promise.resolve();
  }
  // Never copy signed links into the offline exam cache.
  const clean = {...visit, outputs:undefined, complaint:undefined};
  return changeDraft(id, old => old ? reconcile(old,clean) : {...newDraft(clean),reply});
}

export function useReplyDraft(id:string):[string,(text:string)=>void,boolean] {
  const data = useDrafts();
  const setText = useCallback((reply:string) => {
    if (state.store !== data.store) return;
    update({replies:{...state.replies,[id]:reply}});
    if (state.drafts[id]) void changeDraft(id,d=>d && {...d,reply}).catch(()=>{});
  },[id,data.store]);
  return [data.replies[id] ?? "",setText,data.ready];
}
