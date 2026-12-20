// Ciphertext and non-exportable keys are stored in IndexedDB. Never persist a JWT here.
// The authenticated worker and record name are bound to each encrypted value.
let dbPromise: Promise<IDBDatabase> | undefined;
function open() {
  return dbPromise ??= new Promise<IDBDatabase>((resolve, reject) => {
    const req = indexedDB.open("saans-private", 1);
    req.onupgradeneeded = () => req.result.createObjectStore("records");
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function query<T>(action: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open();
  return new Promise((resolve, reject) => {
    const tx = db.transaction("records", "readwrite");
    const request = action(tx.objectStore("records"));
    tx.oncomplete = () => resolve(request.result);
    tx.onabort = () => reject(tx.error);
  });
}

async function workerKey(worker: string): Promise<CryptoKey> {
  const id = "key/" + worker;
  const existing = await query(s => s.get(id));
  if (existing) return existing;
  const key = await crypto.subtle.generateKey({ name: "AES-GCM", length: 256 }, false, ["encrypt","decrypt"]);
  try {
    await query(s => s.add(key, id));
    return key;
  } catch (error) {
    const other = await query(s => s.get(id));
    if (!other) throw error;
    return other;
  }
}

const bytes = (text: string) => new TextEncoder().encode(text);
export function vault(worker: string) {
  const prefix = "data/" + encodeURIComponent(worker) + "/";
  return {
    async names() {
      const keys = await query(s => s.getAllKeys(IDBKeyRange.bound(prefix, prefix+"\uffff")));
      return keys.map(k => String(k).slice(prefix.length));
    },
    async read<T>(name: string): Promise<T | undefined> {
      const record = await query(s => s.get(prefix + name));
      if (!record) return;
      const raw = await crypto.subtle.decrypt({ name:"AES-GCM", iv:record.iv, additionalData:bytes(prefix+name) },
        await workerKey(worker), record.data);
      return JSON.parse(new TextDecoder().decode(raw));
    },
    async write(name: string, value: unknown) {
      const iv = crypto.getRandomValues(new Uint8Array(12));
      const data = await crypto.subtle.encrypt({ name:"AES-GCM", iv, additionalData:bytes(prefix+name) },
        await workerKey(worker), bytes(JSON.stringify(value)));
      await query(s => s.put({iv, data}, prefix+name));
    },
    async remove(name: string) { await query(s => s.delete(prefix+name)); },
  };
}

// Serialize read/modify/write sequences across routes and, where supported, tabs.
let tail = Promise.resolve();
export function exclusive<T>(work: () => Promise<T>): Promise<T> {
  const run = tail.then(() => navigator.locks ? navigator.locks.request("saans-write", work) : work());
  tail = run.then(() => {}, () => {});
  return run;
}
