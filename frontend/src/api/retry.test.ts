import { beforeEach, expect, it, vi } from "vitest";
import { retryable } from "./retry";
import { exclusive } from "../vault";

const data = new Map<string,unknown>();
const store = {
  async read(key:string) { return structuredClone(data.get(key)); },
  async write(key:string,value:unknown) { data.set(key,structuredClone(value)); },
  async remove(key:string) { data.delete(key); },
};
vi.mock("../drafts",()=>({currentDrafts:()=>({store})}));
beforeEach(()=>data.clear());

it("reuses a registration key after a reload and rotates it after success",async()=>{
  const submit = vi.fn(async (_body:string,id:string)=>id);
  submit.mockRejectedValueOnce(Error("interrupted"));
  await expect(retryable(submit,"start").run("child")).rejects.toThrow("interrupted");
  const next = retryable(submit,"start");
  const [first,second] = await Promise.all([next.run("child"),next.run("child")]);
  expect(submit).toHaveBeenCalledTimes(2);
  expect(first).toBe(submit.mock.calls[0][1]);
  expect(second).toBe(first);
  next.clear();
  await exclusive(async()=>{});
  expect(await retryable(submit,"start").run("child")).not.toBe(first);
});

it("preserves the interrupted sibling's request when the other visit starts",async()=>{
  const submit = vi.fn(async (_child:string,id:string)=>id);
  submit.mockRejectedValueOnce(Error("offline"));
  const visits = retryable(submit,"start");
  await expect(visits.run("first")).rejects.toThrow("offline");
  const successful = await visits.run("second");
  visits.clear("second");
  const retry = retryable(submit,"start");
  expect(await retry.run("first")).toBe(submit.mock.calls[0][1]);
  expect(await retry.run("second")).not.toBe(successful);
});
