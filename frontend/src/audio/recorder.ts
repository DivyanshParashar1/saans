// Records the mother's answer as 16 kHz mono 16-bit WAV, the only format POST /intake/audio accepts.
// Browsers' MediaRecorder gives webm/opus, so we capture raw samples with Web Audio instead and encode here.

export const TARGET_RATE = 16000;
export const MAX_SECONDS = 30;

/** Average-downsample float samples from `fromRate` to `toRate` (both mono). */
export function downsample(input: Float32Array, fromRate: number, toRate = TARGET_RATE): Float32Array {
  if (fromRate === toRate) return input;
  if (fromRate < toRate) throw new Error("upsampling is not supported");
  const ratio = fromRate / toRate;
  const out = new Float32Array(Math.floor(input.length / ratio));
  for (let i = 0; i < out.length; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.min(input.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    for (let j = start; j < end; j++) sum += input[j];
    out[i] = end > start ? sum / (end - start) : 0;
  }
  return out;
}

/** 16-bit PCM mono WAV bytes. */
export function encodeWav(samples: Float32Array, rate = TARGET_RATE): Uint8Array {
  const bytes = new Uint8Array(44 + samples.length * 2);
  const v = new DataView(bytes.buffer);
  const str = (o: number, s: string) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  str(0, "RIFF");
  v.setUint32(4, 36 + samples.length * 2, true);
  str(8, "WAVE");
  str(12, "fmt ");
  v.setUint32(16, 16, true); // PCM chunk size
  v.setUint16(20, 1, true); // PCM
  v.setUint16(22, 1, true); // mono
  v.setUint32(24, rate, true);
  v.setUint32(28, rate * 2, true); // byte rate
  v.setUint16(32, 2, true); // block align
  v.setUint16(34, 16, true); // bits
  str(36, "data");
  v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return bytes;
}

export function toBase64(bytes: Uint8Array): string {
  let bin = "";
  for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return btoa(bin);
}

export interface Recording {
  wavBase64: string;
  seconds: number;
}

/**
 * Start recording from the microphone. Call `stop()` to get the WAV; it also stops by itself after
 * MAX_SECONDS (then `onAutoStop` gets the recording). `level` reports loudness 0..1 for a meter.
 */
export async function startRecording(opts: {
  onLevel?: (level: number) => void;
  onAutoStop?: (r: Recording) => void;
} = {}): Promise<{ stop: () => Recording; cancel: () => void }> {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
  const ctx = new AudioContext();
  const source = ctx.createMediaStreamSource(stream);
  // ScriptProcessorNode is deprecated but works everywhere without serving a worklet file.
  const node = ctx.createScriptProcessor(4096, 1, 1);
  const chunks: Float32Array[] = [];
  let length = 0;
  let done = false;

  const finish = (): Recording => {
    done = true;
    node.disconnect();
    source.disconnect();
    stream.getTracks().forEach((t) => t.stop());
    void ctx.close();
    const all = new Float32Array(length);
    let o = 0;
    for (const c of chunks) {
      all.set(c, o);
      o += c.length;
    }
    const pcm = downsample(all, ctx.sampleRate);
    return { wavBase64: toBase64(encodeWav(pcm)), seconds: pcm.length / TARGET_RATE };
  };

  node.onaudioprocess = (e) => {
    if (done) return;
    const data = new Float32Array(e.inputBuffer.getChannelData(0));
    chunks.push(data);
    length += data.length;
    if (opts.onLevel) {
      let peak = 0;
      for (const x of data) peak = Math.max(peak, Math.abs(x));
      opts.onLevel(Math.min(1, peak * 1.5));
    }
    if (length / ctx.sampleRate >= MAX_SECONDS) opts.onAutoStop?.(finish());
  };
  source.connect(node);
  node.connect(ctx.destination);

  return {
    stop: finish,
    cancel: () => {
      if (!done) finish();
    },
  };
}
