import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { expiredSession, installIdleLock } from "./idle";

const lock = vi.fn();
let cleanup: () => void;
beforeEach(()=>{
  vi.useFakeTimers();
  vi.spyOn(document,"hidden","get").mockReturnValue(false);
  lock.mockClear();
  cleanup = installIdleLock(lock);
});
afterEach(()=>{
  cleanup();
  sessionStorage.clear();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

it("extends the foreground deadline on input, then locks once",()=>{
  vi.advanceTimersByTime(290000);
  window.dispatchEvent(new Event("keydown"));
  vi.advanceTimersByTime(299999);
  expect(lock).not.toHaveBeenCalled();
  vi.advanceTimersByTime(1);
  expect(lock).toHaveBeenCalledOnce();
  window.dispatchEvent(new Event("pointerdown"));
  expect(lock).toHaveBeenCalledOnce();
});

it("rejects a late resume even if background timers were suspended",()=>{
  vi.spyOn(document,"hidden","get").mockReturnValue(true);
  document.dispatchEvent(new Event("visibilitychange"));
  vi.setSystemTime(Date.now()+60001);
  expect(expiredSession()).toBe(true);
  vi.spyOn(document,"hidden","get").mockReturnValue(false);
  document.dispatchEvent(new Event("visibilitychange"));
  expect(lock).toHaveBeenCalledOnce();
});

it("keeps an active worker signed in after a brief interruption",()=>{
  vi.spyOn(document,"hidden","get").mockReturnValue(true);
  document.dispatchEvent(new Event("visibilitychange"));
  vi.advanceTimersByTime(30000);
  vi.spyOn(document,"hidden","get").mockReturnValue(false);
  document.dispatchEvent(new Event("visibilitychange"));
  vi.advanceTimersByTime(60000);
  expect(lock).not.toHaveBeenCalled();
});
