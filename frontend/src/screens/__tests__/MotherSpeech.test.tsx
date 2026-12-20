import { act, renderHook } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { useSpeech } from "../../components/Didi";

afterEach(() => { vi.unstubAllGlobals(); localStorage.removeItem("saans.voice"); });

function browser(local: boolean) {
  const speak = vi.fn();
  const cloud = { lang: "hi-IN", localService: false };
  const installed = { lang: "hi-IN", localService: true };
  vi.stubGlobal("speechSynthesis", {
    speak, cancel: vi.fn(), getVoices: () => local ? [cloud, installed] : [cloud],
  });
  vi.stubGlobal("SpeechSynthesisUtterance", class {
    constructor(public text: string) {}
  });
  return { speak, installed };
}

test("no cloud voice or default voice is used when Hindi is not installed", () => {
  const { speak } = browser(false);
  const { result, unmount } = renderHook(useSpeech);
  act(() => result.current.say("नमस्ते"));
  expect(speak).not.toHaveBeenCalled();
  expect(result.current.failed).toBe(true);
  unmount();
});

test("native mode uses an installed Hindi voice even if a Polly URL exists", async () => {
  const { speak, installed } = browser(true);
  vi.stubGlobal("Audio", class {
    play() { return Promise.reject(new Error("Expired")); }
    pause() {}
  });
  const { result, unmount } = renderHook(useSpeech);
  await act(async () => result.current.say("नमस्ते", "https://example.org/audio.mp3"));
  expect(speak).toHaveBeenCalledWith(expect.objectContaining({ voice: installed, text: "नमस्ते" }));
  unmount();
});

test("a late playback error after stop never restarts speech", async () => {
  localStorage.setItem("saans.voice", "gnani-polly");
  const { speak } = browser(true);
  vi.stubGlobal("Audio", class {
    play() { return Promise.reject(new Error("Stopped")); }
    pause() {}
  });
  const { result, unmount } = renderHook(useSpeech);
  await act(async () => {
    result.current.say("नमस्ते", "https://example.org/audio.mp3");
    result.current.stop();
  });
  expect(speak).not.toHaveBeenCalled();
  unmount();
});

test("Polly alone uses the selected English text and does not invoke an installed voice", async () => {
  localStorage.setItem("saans.voice", "polly");
  const { speak } = browser(true);
  const fetch = vi.fn(async () => new Response(JSON.stringify({ audioBase64: "bXAz" })));
  const play = vi.fn(async () => {});
  vi.stubGlobal("fetch", fetch);
  vi.stubGlobal("Audio", class {
    play = play;
    pause() {}
  });
  const { result, unmount } = renderHook(useSpeech);
  await act(async () => result.current.say("Hello", undefined, "en"));
  expect(fetch).toHaveBeenCalledWith(expect.stringMatching(/\/voice\/polly$/),
    expect.objectContaining({ body: JSON.stringify({ text: "Hello", language: "en" }) }));
  expect(play).toHaveBeenCalledTimes(1);
  expect(speak).not.toHaveBeenCalled();
  unmount();
});
