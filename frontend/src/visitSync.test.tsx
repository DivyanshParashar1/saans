import { act, cleanup, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api, ApiError } from "./api/client";
import type { Visit } from "./api/types";
import { changeDraft, currentDrafts, openDrafts, rememberVisit, useReplyDraft } from "./drafts";
import { useVisit } from "./useVisit";
import { conflicts, newDraft, pending, preview, reconcile, type Draft } from "./visitSync";

// Exercise the actual write queue and React subscriptions. Only the IndexedDB boundary
// is replaced. JSON round trips prevent an in-memory mutation from faking persistence.
const workers = new Map<string, Map<string, string>>();
vi.mock("./vault", async original => ({
  ...await original<typeof import("./vault")>(),
  vault(worker: string) {
    const data = workers.get(worker) ?? new Map<string, string>();
    workers.set(worker, data);
    return {
      names: async () => [...data.keys()],
      read: async (key: string) => JSON.parse(data.get(key)!),
      write: async (key: string, value: unknown) => { data.set(key, JSON.stringify(value)); },
      remove: async (key: string) => { data.delete(key); },
    };
  },
}));

const visit = (overrides: Partial<Visit> = {}): Visit => ({
  visitId: "v1", workerId: "nurse", childId: "child", caregiverId: "family", facilityId: "facility",
  ageMonths: 8, startedAt: "2026-12-19T10:00:00Z", visitDate: "2026-12-19", version: 1, status: "EXAM",
  intake: { turns: 0, missingFacts: [], askedFacts: [], done: true },
  findings: { dangerSigns: {}, infantSigns: {}, redFlags: {} }, ...overrides,
});
const oxygen = (value: number, version: number): Visit => visit({
  version, findings: { ...visit().findings, spo2: { value, source: "MANUAL" } },
});
const edited = (): Draft => ({
  ...newDraft(oxygen(97, 1)),
  edits: { spo2: { value: 94, source: "MANUAL", before: { value: 97, source: "MANUAL" } } },
});
const offline = () => new ApiError(0, "NETWORK", "offline");

function wrapper({ children }: { children: ReactNode }) {
  return <MemoryRouter initialEntries={["/visits/v1/review"]}>
    <Routes><Route path="/visits/:visitId/review" element={children} /></Routes>
  </MemoryRouter>;
}
beforeEach(async () => {
  workers.clear();
  await openDrafts("nurse");
  vi.spyOn(api, "getVisit").mockResolvedValue(visit());
  vi.spyOn(api, "getChild").mockResolvedValue({
    childId: "child", caregiverId: "family", dateOfBirth: "2026-04-19", name: "Diya", sex: "F", conditions: [],
  });
  vi.spyOn(api, "setFinding").mockRejectedValue(offline());
});
afterEach(async () => {
  cleanup();
  await openDrafts();
  vi.restoreAllMocks();
});

describe("visit reconciliation", () => {
  it("previews nested negative answers and numeric readings without mutating the server snapshot", () => {
    const d = edited();
    d.edits["danger_signs.convulsions"] = { value: false, source: "CAREGIVER_ANSWER" };
    d.edits.breath_rate = { value: 56, source: "COUNTED" };
    const next = preview(d);
    expect(next.findings.dangerSigns.convulsions.value).toBe(false);
    expect(next.findings.breathRate?.value).toBe(56);
    expect(d.base).toEqual(oxygen(97, 1));
    expect(conflicts(d)).toEqual([]);
  });

  it("ignores older records, rejects mixed identities and clears only matching acknowledgements", () => {
    const d = edited();
    expect(reconcile(d, oxygen(94, 0))).toBe(d);
    expect(() => reconcile(d, visit({ visitId: "v2" }))).toThrow();
    expect(() => reconcile(d, visit({ childId: "other" }))).toThrow();
    expect(conflicts(reconcile(d, oxygen(97, 2)))).toEqual([]);
    const device = oxygen(94, 2);
    device.findings.spo2!.source = "DEVICE";
    expect(conflicts(reconcile(d, device))).toEqual(["spo2"]);
    expect(pending(reconcile(d, oxygen(94, 2)))).toBe(false);
  });

  it.each(["ABANDONED", "CLOSED", "ASSESSED"] as const)("never overlays pending answers onto %s", async status => {
    await changeDraft("v1", edited);
    const terminal = { ...oxygen(96, 2), status };
    await rememberVisit(terminal);
    await openDrafts("nurse");
    const d = currentDrafts().drafts.v1;
    expect(preview(d)).toEqual(terminal);
    expect(conflicts(d)).toEqual(["spo2"]);
    expect(d.edits.spo2.value).toBe(94);
  });
});

describe("worker draft lifecycle", () => {
  it("clears a clean draft only for the matching child and current terminal version", async () => {
    await rememberVisit(oxygen(94, 4));
    await rememberVisit(visit({ status: "CLOSED", version: 2 }));
    await rememberVisit(visit({ status: "CLOSED", childId: "other", version: 5 }));
    expect(currentDrafts().drafts.v1.base.version).toBe(4);
    await rememberVisit(visit({ status: "CLOSED", version: 5 }));
    expect(currentDrafts().drafts.v1).toBeUndefined();
    expect(workers.get("nurse")!.has("visit/v1")).toBe(false);
  });

  it("restores the latest unsent reply without signed URLs and ignores an old worker's callbacks", async () => {
    await rememberVisit(visit({ outputs: { familyPageUrl: "private-link", audioUrl: "private-audio" } }));
    const hook = renderHook(() => useReplyDraft("v1"));
    const setReply = hook.result.current[1];
    act(() => { setReply("चार"); setReply("चार दिन"); });
    await waitFor(() => expect(currentDrafts().writing).toBe(0));
    hook.unmount();
    expect(workers.get("nurse")!.get("visit/v1")).not.toContain("private-");
    await openDrafts();
    await openDrafts("other");
    setReply("late callback");
    expect(currentDrafts().replies).toEqual({});
    expect(currentDrafts().drafts).toEqual({});
    await openDrafts("nurse");
    expect(currentDrafts().replies.v1).toBe("चार दिन");
  });

  it("isolates corrupt records until explicit discard and retains old unsynced edits", async () => {
    const data = workers.get("nurse")!;
    data.set("visit/bad", "{bad");
    data.set("visit/v1", JSON.stringify({ ...edited(), updated: 0 }));
    data.set("visit/old", JSON.stringify({ ...newDraft(visit({ visitId: "old" })), updated: 0 }));
    await openDrafts("nurse");
    expect(currentDrafts().broken).toEqual(["bad"]);
    expect(currentDrafts().drafts.v1.edits.spo2.value).toBe(94);
    expect(data.has("visit/old")).toBe(false);
    await expect(changeDraft("bad", edited)).rejects.toThrow();
    expect(data.get("visit/bad")).toBe("{bad");
    await changeDraft("bad", () => undefined, true);
    expect(currentDrafts().broken).toEqual([]);
    expect(data.has("visit/bad")).toBe(false);
  });
});

describe("useVisit sync", () => {
  it("does not report offline success if the local save also failed", async () => {
    const { result } = renderHook(useVisit, { wrapper });
    await waitFor(() => expect(result.current.child).not.toBeNull());
    vi.spyOn(currentDrafts().store!, "write").mockRejectedValueOnce(new Error("storage full"));
    await act(async () => {
      await expect(result.current.saveFinding("spo2", 94, "MANUAL")).rejects.toThrow();
    });
    expect(currentDrafts().failed).toBe(true);
    expect(currentDrafts().writing).toBe(0);
    expect(currentDrafts().drafts.v1.edits.spo2.value).toBe(94);
  });

  it("surfaces an authorization failure instead of treating it as an offline save", async () => {
    const forbidden = new ApiError(403, "FORBIDDEN", "consent withdrawn");
    vi.mocked(api.setFinding).mockRejectedValueOnce(forbidden);
    const { result } = renderHook(useVisit, { wrapper });
    await waitFor(() => expect(result.current.child).not.toBeNull());
    await act(async () => {
      await expect(result.current.saveFinding("spo2", 94, "MANUAL")).rejects.toBe(forbidden);
    });
    expect(currentDrafts().drafts.v1.base.version).toBe(1);
  });

  it("blocks assessment when an unsent reply would be stranded", async () => {
    await changeDraft("v1", () => ({ ...edited(), reply: "चार दिन" }));
    vi.mocked(api.getVisit).mockResolvedValue(oxygen(97, 1));
    const { result } = renderHook(useVisit, { wrapper });
    await waitFor(() => expect(result.current.child).not.toBeNull());
    await expect(result.current.sync(true)).rejects.toThrow();
    expect(api.setFinding).not.toHaveBeenCalled();
    expect(currentDrafts().replies.v1).toBe("चार दिन");
  });

  it("rejects a matching value from a different source and retains the original edit", async () => {
    const device = oxygen(94, 2);
    device.findings.spo2!.source = "DEVICE";
    vi.mocked(api.setFinding).mockResolvedValueOnce(device);
    const { result } = renderHook(useVisit, { wrapper });
    await waitFor(() => expect(result.current.child).not.toBeNull());
    await act(async () => {
      await expect(result.current.saveFinding("spo2", 94, "MANUAL")).rejects.toThrow();
    });
    expect(currentDrafts().drafts.v1.edits.spo2.source).toBe("MANUAL");
    expect(currentDrafts().drafts.v1.base.version).toBe(1);
  });

  it("rebases an in-flight correction on the first acknowledged version", async () => {
    let finish!: (v: Visit) => void;
    const patch = vi.mocked(api.setFinding)
      .mockReturnValueOnce(new Promise(resolve => { finish = resolve; }))
      .mockResolvedValueOnce(oxygen(95, 3));
    const { result } = renderHook(useVisit, { wrapper });
    await waitFor(() => expect(result.current.child).not.toBeNull());
    let first!: Promise<Visit>;
    let second!: Promise<Visit>;
    await act(async () => { first = result.current.saveFinding("spo2", 94, "MANUAL"); });
    await waitFor(() => expect(patch).toHaveBeenCalledOnce());
    await act(async () => { second = result.current.saveFinding("spo2", 95, "MANUAL"); });
    await act(async () => {
      finish(oxygen(94, 2));
      await Promise.all([first, second]);
    });
    expect(patch.mock.calls).toEqual([["v1", "spo2", 94, "MANUAL", 1], ["v1", "spo2", 95, "MANUAL", 2]]);
    expect(pending(currentDrafts().drafts.v1)).toBe(false);
    expect(result.current.visit?.findings.spo2?.value).toBe(95);
  });

  it("survives an offline restart and replays each answer once with successive server versions", async () => {
    const first = renderHook(useVisit, { wrapper });
    await waitFor(() => expect(first.result.current.child?.name).toBe("Diya"));
    await act(async () => {
      await first.result.current.saveFinding("spo2", 94, "MANUAL");
      await first.result.current.saveFinding("danger_signs.convulsions", false, "CAREGIVER_ANSWER");
    });
    first.unmount();
    await openDrafts();
    await openDrafts("nurse");
    vi.mocked(api.getVisit).mockRejectedValue(offline());
    const again = renderHook(useVisit, { wrapper });
    await act(async () => { await again.result.current.reload(); });
    expect(again.result.current.error).toBeNull();
    expect(again.result.current.visit?.findings.spo2?.value).toBe(94);
    expect(again.result.current.visit?.findings.dangerSigns.convulsions.value).toBe(false);

    const saved = oxygen(94, 3);
    saved.findings.dangerSigns.convulsions = { value: false, source: "CAREGIVER_ANSWER" };
    const patch = vi.mocked(api.setFinding).mockClear()
      .mockResolvedValueOnce(oxygen(94, 2)).mockResolvedValueOnce(saved);
    await act(async () => { await Promise.all([again.result.current.sync(), again.result.current.sync()]); });
    expect(patch.mock.calls).toEqual([
      ["v1", "spo2", 94, "MANUAL", 1],
      ["v1", "danger_signs.convulsions", false, "CAREGIVER_ANSWER", 2],
    ]);
    expect(pending(currentDrafts().drafts.v1)).toBe(false);
    expect(again.result.current.visit?.version).toBe(3);
  });

  it("reloads a 409 and blocks retry until the nurse explicitly resolves the changed field", async () => {
    vi.mocked(api.getVisit).mockResolvedValueOnce(oxygen(97, 1)).mockResolvedValue(oxygen(96, 2));
    const patch = vi.mocked(api.setFinding).mockRejectedValueOnce(new ApiError(409, "CONFLICT", "stale"));
    const { result } = renderHook(useVisit, { wrapper });
    await waitFor(() => expect(result.current.child).not.toBeNull());
    await act(async () => {
      await expect(result.current.saveFinding("spo2", 94, "MANUAL")).rejects.toThrow();
      await expect(result.current.sync()).rejects.toThrow();
    });
    expect(patch).toHaveBeenCalledTimes(1);
    const d = currentDrafts().drafts.v1;
    expect(conflicts(d)).toEqual(["spo2"]);
    expect(d.base.findings.spo2?.value).toBe(96);
    expect(d.edits.spo2.value).toBe(94);
    patch.mockResolvedValueOnce(oxygen(95, 3));
    await act(async () => { await result.current.saveFinding("spo2", 95, "MANUAL"); });
    expect(patch).toHaveBeenLastCalledWith("v1", "spo2", 95, "MANUAL", 2);
    expect(pending(currentDrafts().drafts.v1)).toBe(false);
  });

  it("rejects late server writes after sign-out without losing the first worker's pending answer", async () => {
    let finish!: (v: Visit) => void;
    vi.mocked(api.setFinding).mockReturnValueOnce(new Promise(resolve => { finish = resolve; }));
    const { result, unmount } = renderHook(useVisit, { wrapper });
    await waitFor(() => expect(result.current.child).not.toBeNull());
    let save!: Promise<Visit>;
    await act(async () => { save = result.current.saveFinding("spo2", 94, "MANUAL"); });
    await waitFor(() => expect(api.setFinding).toHaveBeenCalledOnce());
    unmount();
    await openDrafts("other");
    finish(oxygen(94, 2));
    await expect(save).rejects.toThrow();
    expect(currentDrafts().drafts).toEqual({});
    await openDrafts("nurse");
    expect(currentDrafts().drafts.v1.edits.spo2.value).toBe(94);
  });
});
