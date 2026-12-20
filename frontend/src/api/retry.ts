import { currentDrafts } from "../drafts";
import { exclusive } from "../vault";

// Stable request IDs survive retries and app restarts. Payloads never enter plaintext storage.
type Attempt = { id:string; expires:number };
type Attempts = Record<string,Attempt>;

export function retryable<T, R>(submit: (body:T,requestId:string)=>Promise<R>, operation?:string) {
  const attempts = new Map<string,{id:string;result?:Promise<R>}>();
  const slot = operation && "retry/"+operation;
  const run = (body:T) => {
    const key = JSON.stringify(body);
    let attempt = attempts.get(key);
    if (!attempt) {
      attempt = {id:crypto.randomUUID()};
      attempts.set(key,attempt);
    }
    const current = attempt;
    const {store,failed} = currentDrafts();
    const send = async () => {
      if (store && slot && !failed) {
        current.id = await exclusive(async () => {
          const old = await store.read<Attempts>(slot) ?? {};
          const valid = Object.fromEntries(Object.entries(old).filter(([,a])=>a.expires>Date.now()));
          const saved = valid[key] ?? {id:current.id,expires:Date.now()+86400000};
          valid[key] = saved;
          await store.write(slot,valid);
          return saved.id;
        });
        if (store !== currentDrafts().store) throw Error("Session ended");
      }
      return submit(body,current.id);
    };
    return current.result ??= send().catch(error => {
      current.result = undefined;
      throw error;
    });
  };
  const clear = (body?:T) => {
    const {store} = currentDrafts();
    const key = body === undefined ? undefined : JSON.stringify(body);
    const ids = new Set<string>();
    for (const [name,attempt] of attempts) {
      if (key !== undefined && key !== name) continue;
      ids.add(attempt.id);
      attempts.delete(name);
    }
    if (store && slot) void exclusive(async () => {
      const saved = await store.read<Attempts>(slot) ?? {};
      const rest = Object.fromEntries(Object.entries(saved).filter(([,a])=>!ids.has(a.id)));
      if (Object.keys(rest).length) await store.write(slot,rest);
      else await store.remove(slot);
    }).catch(()=>{ /* Persisted IDs expire even when cleanup fails. */ });
  };
  return {run,clear};
}
