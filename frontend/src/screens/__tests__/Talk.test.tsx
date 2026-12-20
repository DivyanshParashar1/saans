import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "../../api/client";
import visitStart from "../../api/fixtures/visit_start.json";
import type { TalkResponse, Visit } from "../../api/types";
import type { ReplyAudio } from "../../audio/player";
import type { VadHandlers, VoiceDetector } from "../../audio/vad";
import { AuthProvider } from "../../auth";
import { LangProvider } from "../../i18n";
import Talk from "../Talk";
import { openDrafts } from "../../drafts";

vi.mock("../../App", () => ({ PATHS: { exam: (id:string) => "/visits/" + id + "/exam" } }));

vi.mock("../../api/client", async (orig) => ({
  ...(await orig<typeof import("../../api/client")>()),
  api: { talk: vi.fn(), decideSuggestion: vi.fn() },
  setDevWorker: vi.fn(),
  getDevWorker: vi.fn(() => null),
}));

const V = visitStart.visitId;

/** A fake VAD: the test calls speechStart()/speechEnd() itself. */
function fakeVad() {
  let h!: VadHandlers;
  const det: VoiceDetector = { start: vi.fn(async () => {}), pause: vi.fn(async () => {}), destroy: vi.fn(async () => {}) };
  return {
    det,
    factory: async (handlers: VadHandlers) => {
      h = handlers;
      return det;
    },
    speechStart: () => act(() => h.onSpeechStart()),
    speechEnd: (a = new Float32Array([0, 0.25, -0.25])) => act(() => h.onSpeechEnd(a)),
  };
}

/** A fake Audio: a test finishes it with end(). */
function fakeAudio() {
  const made: (ReplyAudio & { src: string; end: () => void })[] = [];
  const factory = (src: string) => {
    const a = {
      src,
      currentTime: 0,
      duration: 10,
      onended: null as null | (() => void),
      onerror: null as null | (() => void),
      play: vi.fn(async () => {}),
      pause: vi.fn(),
      end() {
        act(() => a.onended?.());
      },
    };
    made.push(a);
    return a;
  };
  return { made, factory };
}

const reply = (over: Partial<TalkResponse> = {}): TalkResponse => ({
  visit: visitStart as unknown as Visit,
  language: "en",
  transcript: null,
  heard: true,
  reply: { eventId: "T1", text: "Hello, I am Didi. What is the problem?" },
  replyAudioBase64: "QUJD",
  understood: [],
  missing: [],
  done: false,
  error: null,
  ...over,
});

function setup(lang: "en" | "hi" = "en") {
  localStorage.setItem("saans.lang", lang);
  const vad = fakeVad();
  const audio = fakeAudio();
  render(
    <LangProvider>
      <AuthProvider>
        <MemoryRouter initialEntries={[`/visits/${V}/talk`]}>
          <Routes>
            <Route path="/visits/:visitId/talk" element={<Talk createVad={vad.factory} createAudio={audio.factory} />} />
            <Route path="/visits/:visitId/exam" element={<div>EXAM PAGE</div>} />
          </Routes>
        </MemoryRouter>
      </AuthProvider>
    </LangProvider>,
  );
  return { vad, audio };
}

class FakeRecognition {
  static available = vi.fn(async () => "available");
  static latest: FakeRecognition;
  processLocally = false;
  lang = "";
  start = vi.fn(() => { FakeRecognition.latest = this; });
  abort = vi.fn();
  onspeechstart?: () => void;
  onresult?: (e: unknown) => void;
  emit(transcript: string, final = true) {
    act(() => this.onresult?.({ resultIndex: 0, results: [{ isFinal: final, 0: { transcript } }] }));
  }
}

class FakeUtterance {
  lang = "";
  text: string;
  constructor(text: string) { this.text = text; }
  onboundary?: (e: {charIndex: number}) => void;
  onend?: () => void;
}

const phase = () => screen.getByRole("status", { name: /./ }).getAttribute("data-phase");
const start = async () => userEvent.click(await screen.findByRole("button", { name: "Start" }));

describe("Talk", () => {
  afterEach(() => { vi.unstubAllGlobals(); localStorage.removeItem("saans.voice"); });
  beforeEach(async () => {
    await openDrafts();
    localStorage.setItem("saans.voice", "gnani-polly");
    vi.clearAllMocks();
    vi.mocked(api.talk).mockResolvedValue(reply());
    vi.mocked(api.decideSuggestion).mockResolvedValue(visitStart as unknown as Visit);
  });

  it("waits for Start, then opens the conversation, plays Didi's opening and listens", async () => {
    const { vad, audio } = setup();
    expect(phase()).toBe("idle");
    expect(api.talk).not.toHaveBeenCalled();
    await start();
    expect(vad.det.start).toHaveBeenCalled();
    await waitFor(() => expect(api.talk).toHaveBeenCalledWith(V, { language: "en", replyAudio: true }));
    expect(await screen.findByText("Hello, I am Didi. What is the problem?")).toBeInTheDocument();
    expect(audio.made[0].src).toBe("QUJD");
    expect(phase()).toBe("speaking");
    audio.made[0].end();
    expect(phase()).toBe("listening");
  });

  it("replays the same audio without a server turn and cannot acknowledge a cut-off replay", async () => {
    const { vad, audio } = setup();
    await start();
    await waitFor(() => expect(audio.made.length).toBe(1));
    audio.made[0].end();
    await userEvent.click(await screen.findByRole("button", { name: "Replay" }));
    expect(audio.made[1].src).toBe(audio.made[0].src);
    expect(api.talk).toHaveBeenCalledTimes(1);
    vad.speechStart();
    vad.speechEnd();
    await waitFor(() => expect(api.talk).toHaveBeenCalledTimes(2));
    expect(vi.mocked(api.talk).mock.calls[1][1]?.heardEventId).toBeUndefined();
    expect(vi.mocked(api.talk).mock.calls[1][1]?.interrupted).toMatchObject({ eventId:"T1" });
  });

  it("reports a missing voice without acknowledging playback or substituting another question", async () => {
    vi.mocked(api.talk).mockResolvedValueOnce(reply({ replyAudioBase64: null, replyAudioError: "offline" }));
    const { vad } = setup();
    await start();
    expect(await screen.findByText(/Voice is unavailable/)).toBeInTheDocument();
    vad.speechEnd();
    await waitFor(() => expect(api.talk).toHaveBeenCalledTimes(2));
    expect(vi.mocked(api.talk).mock.calls[1][1]?.heardEventId).toBeUndefined();
  });

  it("sends the mother's speech as a WAV on speech end and shows both captions", async () => {
    const { vad, audio } = setup();
    await start();
    await screen.findByText(/Hello, I am Didi/);
    audio.made[0].end();
    vi.mocked(api.talk).mockResolvedValueOnce(reply({ transcript: "cough for four days", reply: { eventId: "T2", text: "Is it four days?" } }));
    await vad.speechEnd();
    await waitFor(() => expect(api.talk).toHaveBeenCalledTimes(2));
    const body = vi.mocked(api.talk).mock.calls[1][1]!;
    expect(atob(body.audioBase64!).startsWith("RIFF")).toBe(true);
    expect(body.interrupted).toBeUndefined();
    expect(body.heardEventId).toBe("T1");
    expect(await screen.findByText("cough for four days")).toBeInTheDocument();
    expect(await screen.findByText("Is it four days?")).toBeInTheDocument();
  });

  it("barge-in stops Didi's audio and sends interrupted with the played characters on the next turn", async () => {
    const { vad, audio } = setup();
    await start();
    await screen.findByText(/Hello, I am Didi/);
    const a = audio.made[0];
    a.currentTime = 5; // half of 10 s
    await vad.speechStart();
    expect(a.pause).toHaveBeenCalled();
    expect(phase()).toBe("listening");
    await vad.speechEnd();
    await waitFor(() => expect(api.talk).toHaveBeenCalledTimes(2));
    const text = "Hello, I am Didi. What is the problem?";
    expect(vi.mocked(api.talk).mock.calls[1][1]!.interrupted).toEqual({ eventId: "T1", playedChars: Math.round(text.length / 2) });
    expect(vi.mocked(api.talk).mock.calls[1][1]!.heardEventId).toBeUndefined();
    // sent once only
    await waitFor(() => expect(phase()).toBe("speaking"));
    audio.made.at(-1)!.end();
    await vad.speechEnd();
    await waitFor(() => expect(api.talk).toHaveBeenCalledTimes(3));
    expect(vi.mocked(api.talk).mock.calls[2][1]!.interrupted).toBeUndefined();
  });

  it("ignores speech while a request is in flight", async () => {
    const { vad, audio } = setup();
    await start();
    await screen.findByText(/Hello, I am Didi/);
    audio.made[0].end();
    let release!: (r: TalkResponse) => void;
    vi.mocked(api.talk).mockReturnValueOnce(new Promise((r) => (release = r)));
    await vad.speechEnd();
    expect(phase()).toBe("thinking");
    await vad.speechEnd();
    expect(api.talk).toHaveBeenCalledTimes(2);
    await act(async () => release(reply({ replyAudioBase64: null })));
    expect(phase()).toBe("listening"); // no audio: text only, keeps listening
  });

  it("lets nurses confirm only pending suggestions", async () => {
    setup();
    vi.mocked(api.talk).mockResolvedValue(
      reply({
        understood: [
          { fact: "cough_days", value: 4, quote: "four days", status: "CONFIRMED", eventId: "S1" },
          { fact: "danger_signs.convulsions", value: false, quote: "no fits", status: "DENIED", eventId: "S2" },
          { fact: "danger_signs.lethargic", value: true, quote: "very sleepy", status: "PENDING", eventId: "S3" },
        ],
      }),
    );
    await start();
    const cough = await screen.findByTestId("understood-cough_days");
    expect(cough).toHaveTextContent("✓");
    expect(cough).toHaveTextContent("“four days”");
    expect(screen.getByTestId("understood-danger_signs.convulsions")).toHaveTextContent("No");
    expect(screen.getByTestId("understood-danger_signs.lethargic")).toHaveTextContent("checking…");
    expect(screen.getByTestId("understood-danger_signs.lethargic")).toHaveTextContent("“very sleepy”");
    await userEvent.click(screen.getByRole("button", { name: "Confirm" }));
    expect(api.decideSuggestion).toHaveBeenCalledWith(V, "S3", "CONFIRMED", 1);
    expect(screen.queryByText(/Hello, I am Didi/)).toBeNull();
    expect(screen.getByText(/Answer saved/)).toBeInTheDocument();
    expect(screen.getByTestId("understood-danger_signs.lethargic")).toHaveTextContent("✓");
    expect(screen.queryByRole("button", { name: /confirm|dismiss/i })).toBeNull();
  });

  it("keeps a suggestion pending after a failed dismissal and lets the nurse retry", async () => {
    const { vad, audio } = setup();
    vi.mocked(api.talk).mockResolvedValueOnce(reply({ understood: [
      { fact: "cough_days", value: 4, quote: "four days", status: "PENDING", eventId: "S4" },
    ] }));
    vi.mocked(api.decideSuggestion).mockRejectedValueOnce(new ApiError(0, "NETWORK", "Cannot reach the server."));
    await start();
    await screen.findByText(/Hello, I am Didi/);
    audio.made[0].end();
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(await screen.findByText(/Cannot reach the server/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Dismiss" }));
    expect(api.decideSuggestion).toHaveBeenLastCalledWith(V, "S4", "DISMISSED", 1);
    expect(screen.getByTestId("understood-cough_days")).toHaveTextContent("Dismissed");
    await vad.speechEnd();
    expect(vi.mocked(api.talk).mock.calls[1][1]!.heardEventId).toBeUndefined();
  });

  it("never acknowledges failed playback, even with a late ended callback", async () => {
    const { vad, audio } = setup();
    await start();
    await screen.findByText(/Hello, I am Didi/);
    const player = audio.made[0];
    const ended = player.onended;
    act(() => { player.onerror?.(); ended?.(); });
    await vad.speechEnd();
    const body = vi.mocked(api.talk).mock.calls[1][1]!;
    expect(body.heardEventId).toBeUndefined();
    expect(body.interrupted).toEqual({ eventId: "T1", playedChars: 0 });
  });

  it("clears any previous acknowledgement on backgrounding or a text-only reply", async () => {
    const { vad, audio } = setup();
    await start();
    await screen.findByText(/Hello, I am Didi/);
    audio.made[0].end();
    act(() => { window.dispatchEvent(new Event("pagehide")); });
    expect(phase()).toBe("paused");
    await userEvent.click(screen.getByRole("button", { name: "Resume" }));
    vi.mocked(api.talk).mockResolvedValueOnce(reply({ replyAudioBase64: null }));
    await vad.speechEnd();
    expect(vi.mocked(api.talk).mock.calls[1][1]!.heardEventId).toBeUndefined();
    await waitFor(() => expect(phase()).toBe("listening"));
    await vad.speechEnd();
    expect(vi.mocked(api.talk).mock.calls[2][1]!.heardEventId).toBeUndefined();
  });

  it("language switch sends language on the next turn only", async () => {
    const { vad, audio } = setup();
    await start();
    await screen.findByText(/Hello, I am Didi/);
    audio.made[0].end();
    await userEvent.click(screen.getByRole("button", { name: "हिं" }));
    await vad.speechEnd();
    await waitFor(() => expect(api.talk).toHaveBeenCalledTimes(2));
    expect(vi.mocked(api.talk).mock.calls[1][1]!.language).toBe("hi");
    audio.made.at(-1)!.end();
    await vad.speechEnd();
    await waitFor(() => expect(api.talk).toHaveBeenCalledTimes(3));
    expect(vi.mocked(api.talk).mock.calls[2][1]!.language).toBeUndefined();
  });

  it("goes to the exam screen after Didi's closing audio finishes when done", async () => {
    const { audio } = setup();
    vi.mocked(api.talk).mockResolvedValue(reply({ done: true, reply: { eventId: "T9", text: "Thank you, let us check the baby." } }));
    await start();
    await screen.findByText(/Thank you/);
    expect(screen.queryByText("EXAM PAGE")).toBeNull();
    audio.made[0].end();
    expect(await screen.findByText("EXAM PAGE")).toBeInTheDocument();
  });

  it("goes straight to the exam when done and there is no audio", async () => {
    setup();
    vi.mocked(api.talk).mockResolvedValue(reply({ done: true, replyAudioBase64: null }));
    await start();
    expect(await screen.findByText("EXAM PAGE")).toBeInTheDocument();
  });

  it("speech_unavailable shows the retry caption and keeps listening", async () => {
    const { vad, audio } = setup();
    await start();
    await screen.findByText(/Hello, I am Didi/);
    audio.made[0].end();
    vi.mocked(api.talk).mockResolvedValueOnce(reply({ error: "speech_unavailable", transcript: null, heard: false, reply: null, replyAudioBase64: null }));
    await vad.speechEnd();
    expect(await screen.findByText("Sorry, I didn't catch that, please say it again")).toBeInTheDocument();
    expect(phase()).toBe("listening");
  });

  it("an unavailable conversation model is an error with no substitute question, and Try again re-sends", async () => {
    const { audio } = setup();
    vi.mocked(api.talk).mockRejectedValueOnce(
      new ApiError(503, "CHAT_UNAVAILABLE", "The conversation model is unavailable: throttled"));
    await start();
    expect(await screen.findByText(/conversation model is unavailable/)).toBeInTheDocument();
    expect(audio.made).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(/Hello, I am Didi/)).toBeInTheDocument();
  });

  it("a network error shows the error box and Try again re-sends the same turn", async () => {
    setup();
    vi.mocked(api.talk).mockRejectedValueOnce(new ApiError(0, "NETWORK", "Cannot reach the server."));
    await start();
    expect(await screen.findByText(/Cannot reach the server/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(api.talk).toHaveBeenCalledTimes(2));
    expect(vi.mocked(api.talk).mock.calls[1][1]).toEqual({ language: "en", replyAudio: true });
    expect(await screen.findByText(/Hello, I am Didi/)).toBeInTheDocument();
  });

  it("Type instead sends text; Pause stops the VAD and Resume starts it; End goes to the exam", async () => {
    const { vad, audio } = setup();
    await start();
    await screen.findByText(/Hello, I am Didi/);
    audio.made[0].end();
    await userEvent.type(screen.getByLabelText("Type what the mother said"), "he has a cough");
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    await waitFor(() => expect(vi.mocked(api.talk).mock.calls[1]?.[1]).toMatchObject({ text: "he has a cough" }));
    expect(await screen.findByText("he has a cough")).toBeInTheDocument();
    audio.made.at(-1)!.end();

    await userEvent.click(screen.getByRole("button", { name: "Pause" }));
    expect(vad.det.pause).toHaveBeenCalled();
    expect(phase()).toBe("paused");
    await vad.speechEnd();
    expect(api.talk).toHaveBeenCalledTimes(2); // ignored while paused
    await userEvent.click(screen.getByRole("button", { name: "Resume" }));
    expect(phase()).toBe("listening");
    await userEvent.click(screen.getByRole("button", { name: "End conversation" }));
    expect(await screen.findByText("EXAM PAGE")).toBeInTheDocument();
  });

  it("sends typed text without microphone access, preserving the draft across failures", async () => {
    const { vad } = setup();
    const input = screen.getByLabelText("Type what the mother said");
    await userEvent.type(input, "bad cough");
    vi.mocked(api.talk).mockRejectedValueOnce(new ApiError(0, "NETWORK", "Offline"));
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Offline")).toBeInTheDocument();
    expect(vad.det.start).not.toHaveBeenCalled();
    expect(input).toHaveValue("bad cough");
    expect(screen.getByRole("button", { name: "End conversation" })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("bad cough")).toBeInTheDocument();
    expect(input).toHaveValue("");
    expect(api.talk).toHaveBeenCalledWith(V, { text: "bad cough", language: "en", replyAudio: true });
  });

  it("lets the nurse type while microphone permission is still pending", async () => {
    const { vad } = setup();
    let release!: () => void;
    vi.mocked(vad.det.start).mockImplementation(() => new Promise<void>(resolve => { release = resolve; }));
    await start();
    await userEvent.type(screen.getByLabelText("Type what the mother said"), "cough{Enter}");
    expect(await screen.findByText("cough")).toBeInTheDocument();
    await act(async () => release());
    expect(api.talk).toHaveBeenCalledOnce();
    expect(vad.det.destroy).toHaveBeenCalled();
    expect(phase()).toEqual("paused");
  });

  it("handles a version conflict without resending the text until it is reviewed", async () => {
    setup();
    await start();
    await screen.findByText(/Hello, I am Didi/);
    const input = screen.getByLabelText("Type what the mother said");
    await userEvent.type(input, "four days");
    vi.mocked(api.talk).mockRejectedValueOnce(new ApiError(409, "CONFLICT", "Stale"));
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("Stale")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
    vi.mocked(api.talk).mockResolvedValueOnce(reply({ visit: { ...reply().visit, version: 4 } }));
    await userEvent.click(screen.getByRole("button", { name: "Reload conversation" }));
    expect(input).toHaveValue("four days");
    expect(vi.mocked(api.talk).mock.calls[2][1]).toEqual({ language: "en", replyAudio: true });
    await userEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(vi.mocked(api.talk).mock.calls[3][1]).toMatchObject({ text: "four days", expectedVersion: 4 });
  });

  it("uses only final, foreground on-device Hindi recognition, tied to completed speech", async () => {
    localStorage.removeItem("saans.voice");
    const speak = vi.fn<(utterance:FakeUtterance) => void>();
    vi.stubGlobal("SpeechSynthesisUtterance", FakeUtterance);
    vi.stubGlobal("speechSynthesis", { speak, cancel: vi.fn(), getVoices: () => [{ lang:"hi-IN", localService:true }] });
    vi.stubGlobal("SpeechRecognition", FakeRecognition);
    vi.mocked(api.talk).mockResolvedValue(reply({ language: "hi" }));
    const { audio, vad } = setup("hi");
    await userEvent.click(screen.getByRole("button", { name: "शुरू करें" }));
    await screen.findByText(/Hello, I am Didi/);
    const mic = FakeRecognition.latest;
    expect(mic.lang).toBe("hi-IN");
    expect(mic.processLocally).toBe(true);
    expect(vad.det.start).not.toHaveBeenCalled();
    expect(audio.made).toHaveLength(0);
    act(() => speak.mock.calls[0][0].onend?.());
    mic.emit("हाँ", false);
    expect(api.talk).toHaveBeenCalledTimes(1);
    mic.emit("हाँ");
    mic.emit("हाँ");
    await waitFor(() => expect(api.talk).toHaveBeenCalledTimes(2));
    expect(vi.mocked(api.talk).mock.calls[1][1]).toEqual({ text: "हाँ", replyAudio: false, language: "hi", heardEventId: "T1", expectedVersion: 1 });
    act(() => window.dispatchEvent(new Event("pagehide")));
    expect(mic.abort).toHaveBeenCalled();
    mic.emit("नहीं");
    expect(api.talk).toHaveBeenCalledTimes(2);
  });

  it("never enables cloud browser recognition when an installed pack is unavailable", async () => {
    localStorage.removeItem("saans.voice");
    const startCloud = vi.fn();
    vi.stubGlobal("webkitSpeechRecognition", class { start = startCloud; });
    const { vad } = setup();
    await start();
    expect(vad.det.start).not.toHaveBeenCalled();
    expect(vi.mocked(api.talk).mock.calls[0][1]).toMatchObject({replyAudio:false});
    expect(startCloud).not.toHaveBeenCalled();
  });

  it("speaks using an installed voice and reports only the boundary heard on interruption", async () => {
    const speak = vi.fn<(utterance:FakeUtterance) => void>();
    localStorage.removeItem("saans.voice");
    const cancel = vi.fn();
    vi.stubGlobal("SpeechSynthesisUtterance", FakeUtterance);
    vi.stubGlobal("speechSynthesis", { speak, cancel, getVoices: () => [{ lang:"en-IN", localService:true }] });
    vi.stubGlobal("SpeechRecognition", FakeRecognition);
    vi.mocked(api.talk).mockResolvedValue(reply({ replyAudioBase64:null }));
    setup();
    await start();
    await waitFor(() => expect(speak).toHaveBeenCalledOnce());
    expect(vi.mocked(api.talk).mock.calls[0][1]).toEqual({ language:"en", replyAudio:false });
    const utterance = speak.mock.calls[0][0];
    expect(utterance.lang).toBe("en-IN");
    const mic = FakeRecognition.latest;
    act(() => { utterance.onboundary?.({charIndex:6}); mic.onspeechstart?.(); });
    expect(cancel).toHaveBeenCalled();
    mic.emit("four days");
    expect(vi.mocked(api.talk).mock.calls[1][1]).toMatchObject({ text:"four days", interrupted:{ eventId:"T1", playedChars:6 } });
    expect(vi.mocked(api.talk).mock.calls[1][1]?.heardEventId).toBeUndefined();
    await waitFor(() => expect(speak).toHaveBeenCalledTimes(2));
  });

  it("starts native, opts into cloud, and drops old microphone events when switched back", async () => {
    localStorage.removeItem("saans.voice");
    vi.stubGlobal("SpeechRecognition", FakeRecognition);
    const { vad, audio } = setup();
    await userEvent.click(screen.getByRole("button", { name: /Voice settings/ }));
    const toggle = screen.getByRole("switch", { name: /Gnani/ });
    const playback = screen.getByRole("switch", { name: /Amazon Polly/ });
    expect(playback).not.toBeChecked();
    expect(toggle).not.toBeChecked();
    await userEvent.click(toggle);
    expect(localStorage.getItem("saans.voice")).toBe("gnani");
    expect(playback).not.toBeChecked();
    await userEvent.click(playback);
    expect(localStorage.getItem("saans.voice")).toBe("gnani-polly");
    await start();
    await waitFor(() => expect(audio.made.length).toBe(1));
    expect(vad.det.start).toHaveBeenCalledOnce();
    await userEvent.click(toggle);
    expect(localStorage.getItem("saans.voice")).toBe("polly");
    expect(playback).toBeChecked();
    expect(phase()).toBe("paused");
    expect(vad.det.destroy).toHaveBeenCalled();
    await vad.speechEnd();
    expect(api.talk).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: "Resume" }));
    await waitFor(() => expect(FakeRecognition.latest.processLocally).toBe(true));
  });

  it("uses native recognition and Polly together without sending a recording", async () => {
    localStorage.setItem("saans.voice", "polly");
    vi.stubGlobal("SpeechRecognition", FakeRecognition);
    const { vad, audio } = setup();
    await start();
    await waitFor(() => expect(audio.made).toHaveLength(1));
    expect(vad.det.start).not.toHaveBeenCalled();
    audio.made[0].end();
    FakeRecognition.latest.emit("four days");
    await waitFor(() => expect(api.talk).toHaveBeenCalledTimes(2));
    const body = vi.mocked(api.talk).mock.calls[1][1];
    expect(body).toMatchObject({ text: "four days", replyAudio: true, heardEventId: "T1" });
    expect(body).not.toHaveProperty("audioBase64");
  });

  it("uses Gnani recognition and native playback without requesting Polly", async () => {
    localStorage.setItem("saans.voice", "gnani");
    const speak = vi.fn<(utterance: FakeUtterance) => void>();
    vi.stubGlobal("SpeechSynthesisUtterance", FakeUtterance);
    vi.stubGlobal("speechSynthesis", { speak, cancel: vi.fn(), getVoices: () => [{ lang:"en-IN", localService:true }] });
    const { vad, audio } = setup();
    await start();
    await waitFor(() => expect(speak).toHaveBeenCalledOnce());
    expect(audio.made).toHaveLength(0);
    act(() => speak.mock.calls[0][0].onend?.());
    await vad.speechEnd();
    await waitFor(() => expect(api.talk).toHaveBeenCalledTimes(2));
    expect(vi.mocked(api.talk).mock.calls[1][1]).toMatchObject({
      audioBase64: expect.any(String), replyAudio: false, heardEventId: "T1",
    });
  });

  it("UI text follows the app language", async () => {
    setup("hi");
    expect(await screen.findByRole("button", { name: "शुरू करें" })).toBeInTheDocument();
  });
});
