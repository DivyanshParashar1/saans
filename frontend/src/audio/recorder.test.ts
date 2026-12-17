import { downsample, encodeWav, toBase64 } from "./recorder";

test("encodes 16 kHz mono 16-bit WAV with a valid header", () => {
  const wav = encodeWav(new Float32Array([0, 0.5, -0.5, 1, -1]));
  const v = new DataView(wav.buffer);
  const tag = (o: number) => String.fromCharCode(...wav.subarray(o, o + 4));
  expect(tag(0)).toBe("RIFF");
  expect(tag(8)).toBe("WAVE");
  expect(v.getUint16(20, true)).toBe(1); // PCM
  expect(v.getUint16(22, true)).toBe(1); // mono
  expect(v.getUint32(24, true)).toBe(16000);
  expect(v.getUint16(34, true)).toBe(16);
  expect(v.getUint32(40, true)).toBe(10);
  expect([1, 2, 3, 4].map((i) => v.getInt16(44 + i * 2, true))).toEqual([16383, -16384, 32767, -32768]);
});

test("downsamples 48 kHz to 16 kHz by averaging", () => {
  const out = downsample(new Float32Array([0, 0.3, 0.6, 1, 1, 1]), 48000);
  expect(out.length).toBe(2);
  expect(out[0]).toBeCloseTo(0.3);
  expect(out[1]).toBeCloseTo(1);
});

test("base64 round-trips", () => {
  const bytes = encodeWav(new Float32Array(40000));
  const back = Uint8Array.from(atob(toBase64(bytes)), (c) => c.charCodeAt(0));
  expect(back).toEqual(bytes);
});
