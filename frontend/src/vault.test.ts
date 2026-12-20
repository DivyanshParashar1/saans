// @vitest-environment node
import { afterAll, beforeAll, expect, it, vi } from "vitest";
import { vault } from "./vault";

// Exercise native WebCrypto. Only the database request/transaction boundary is simulated.
const db = new Map<string,unknown>();
beforeAll(()=>{
  const database = {
    transaction() {
      function read(key:string) { return {result:structuredClone(db.get(key))}; }
      function write(value:unknown,key:string) { db.set(key,structuredClone(value)); return {result:key}; }
      const tx = { oncomplete:()=>{},objectStore:()=>({get:read,add:write,put:write}) };
      queueMicrotask(()=>tx.oncomplete());
      return tx;
    },
  };
  vi.stubGlobal("indexedDB", { open() {
    const req = {result:database,onsuccess:()=>{}};
    queueMicrotask(()=>req.onsuccess());
    return req;
  }});
});
afterAll(()=>vi.unstubAllGlobals());

it("round-trips Hindi drafts with non-exportable per-worker keys and fresh IVs",async()=>{
  const store = vault("nurse");
  const draft = {reply:"चार दिन से खाँसी",edits:{chestIndrawing:false}};
  await store.write("visit/1",draft);
  expect(await store.read("visit/1")).toEqual(draft);
  expect((db.get("key/nurse") as CryptoKey).extractable).toBe(false);
  const first = db.get("data/nurse/visit/1");
  expect(first).not.toHaveProperty("reply");
  await store.write("visit/1",draft);
  expect(db.get("data/nurse/visit/1")).not.toEqual(first);
  expect(await vault("other").read("visit/1")).toBeUndefined();
  db.set("data/nurse/visit/2",first);
  await expect(store.read("visit/2")).rejects.toThrow();
});
