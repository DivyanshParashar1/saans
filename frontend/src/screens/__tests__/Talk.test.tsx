import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "../../api/client";
import visitStart from "../../api/fixtures/visit_start.json";
import type { TalkResponse, Visit } from "../../api/types";
import type { ReplyAudio } from "../../audio/player";
import type { VadHandlers, VoiceDetector } from "../../audio/vad";
import { AuthProvider } from "../../auth";
import { LangProvider } from "../../i18n";
import Talk from "../Talk";

vi.mock("../../api/client", async (orig) => ({
  ...(await orig<typeof import("../../api/client")>()),
  api: { talk: vi.fn() },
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

const phase = () => screen.getByRole("status", { name: /./ }).getAttribute("data-phase");
const start = async () => userEvent.click(await screen.findByRole("button", { name: "Start" }));

describe("Talk", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.talk).mockResolvedValue(reply());
  });

  it("waits for Start, then opens the conversation, plays Didi's opening and listens", async () => {
    const { vad, audio } = setup();
    expect(phase()).toBe("idle");
    expect(api.talk).not.toHaveBeenCalled();
    await start();
    expect(vad.det.start).toHaveBeenCalled();
    await waitFor(() => expect(api.talk).toHaveBeenCalledWith(V, {}));
    expect(await screen.findByText("Hello, I am Didi. What is the problem?")).toBeInTheDocument();
    expect(audio.made[0].src).toBe("QUJD");
    expect(phase()).toBe("speaking");
    audio.made[0].end();
    expect(phase()).toBe("listening");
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

  it("lists what Didi understood with each status and no confirm buttons", async () => {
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
    expect(screen.queryByRole("button", { name: /confirm|dismiss/i })).toBeNull();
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

  it("chat_unavailable still plays the reply", async () => {
    const { audio } = setup();
    vi.mocked(api.talk).mockResolvedValue(reply({ error: "chat_unavailable", reply: { eventId: "T3", text: "How many days of cough?" } }));
    await start();
    expect(await screen.findByText("How many days of cough?")).toBeInTheDocument();
    expect(audio.made).toHaveLength(1);
  });

  it("a network error shows the error box and Try again re-sends the same turn", async () => {
    setup();
    vi.mocked(api.talk).mockRejectedValueOnce(new ApiError(0, "NETWORK", "Cannot reach the server."));
    await start();
    expect(await screen.findByText(/Cannot reach the server/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(api.talk).toHaveBeenCalledTimes(2));
    expect(vi.mocked(api.talk).mock.calls[1][1]).toEqual({});
    expect(await screen.findByText(/Hello, I am Didi/)).toBeInTheDocument();
  });

  it("Type instead sends text; Pause stops the VAD and Resume starts it; End goes to the exam", async () => {
    const { vad, audio } = setup();
    await start();
    await screen.findByText(/Hello, I am Didi/);
    audio.made[0].end();
    await userEvent.click(screen.getByRole("button", { name: "Type instead" }));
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

  it("UI text follows the app language", async () => {
    setup("hi");
    expect(await screen.findByRole("button", { name: "शुरू करें" })).toBeInTheDocument();
  });
});
