// Plays Didi's mp3 reply and reports progress for barge-in. The screen only needs this small shape,
// so tests pass a fake in place of the browser's Audio.
export interface ReplyAudio {
  play: () => Promise<void>;
  pause: () => void;
  currentTime: number;
  duration: number;
  onended: (() => void) | null;
  onerror: (() => void) | null;
}

export type AudioFactory = (mp3Base64: string) => ReplyAudio;

export const createReplyAudio: AudioFactory = (b64) => new Audio(`data:audio/mpeg;base64,${b64}`) as unknown as ReplyAudio;

/** How many characters of the reply had been spoken when playback stopped. */
export function playedChars(text: string, currentTime: number, duration: number): number {
  if (!duration || !Number.isFinite(duration)) return 0;
  const frac = Math.min(1, Math.max(0, currentTime / duration));
  return Math.round(text.length * frac);
}
