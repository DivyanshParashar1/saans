// Hands-free turn-taking: Silero voice-activity detection in the browser (@ricky0123/vad-web, ISC licence).
// The screen only sees the small VoiceDetector interface, so tests use a fake. Assets (model, worklet,
// onnxruntime WASM) are served from /vad/ (copied by scripts/copy-vad-assets.mjs), never from a CDN.
import { encodeWav, toBase64 } from "./recorder";

export interface VadHandlers {
  /** Real speech began (blips shorter than MIN_SPEECH_MS never get here). */
  onSpeechStart: () => void;
  /** A turn ended after a pause: 16 kHz mono Float32 samples. */
  onSpeechEnd: (audio: Float32Array) => void;
}

export interface VoiceDetector {
  start: () => Promise<void>;
  pause: () => Promise<void>;
  destroy: () => Promise<void>;
}

export type VadFactory = (handlers: VadHandlers) => Promise<VoiceDetector>;

/** A pause this long ends the mother's turn. */
export const END_OF_TURN_MS = 700;
/** Shorter sounds are ignored. */
export const MIN_SPEECH_MS = 250;

export const MIC_CONSTRAINTS: MediaStreamConstraints = {
  audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
};

/** Speech samples (16 kHz Float32) to base64 of a 16-bit mono WAV, as POST /talk wants it. */
export function samplesToWavBase64(samples: Float32Array): string {
  return toBase64(encodeWav(samples));
}

export const createMicVad: VadFactory = async (handlers) => {
  // loaded on demand: keeps onnxruntime out of the first page load
  const { MicVAD } = await import("@ricky0123/vad-web");
  const base = `${import.meta.env.BASE_URL}vad/`;
  const vad = await MicVAD.new({
    model: "v5",
    baseAssetPath: base,
    onnxWASMBasePath: base,
    redemptionMs: END_OF_TURN_MS,
    minSpeechMs: MIN_SPEECH_MS,
    preSpeechPadMs: 300,
    positiveSpeechThreshold: 0.6,
    negativeSpeechThreshold: 0.4,
    startOnLoad: false,
    getStream: () => navigator.mediaDevices.getUserMedia(MIC_CONSTRAINTS),
    resumeStream: () => navigator.mediaDevices.getUserMedia(MIC_CONSTRAINTS),
    onSpeechRealStart: handlers.onSpeechStart,
    onSpeechEnd: handlers.onSpeechEnd,
  });
  return { start: () => vad.start(), pause: () => vad.pause(), destroy: () => vad.destroy() };
};
