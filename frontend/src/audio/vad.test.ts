import { samplesToWavBase64 } from "./vad";

test("speech samples become base64 of a 16 kHz mono 16-bit WAV", () => {
  const bytes = Uint8Array.from(atob(samplesToWavBase64(new Float32Array([0, 0.5, -0.5]))), (c) => c.charCodeAt(0));
  const v = new DataView(bytes.buffer);
  expect(String.fromCharCode(...bytes.subarray(0, 4))).toBe("RIFF");
  expect(v.getUint32(24, true)).toBe(16000);
  expect(v.getUint16(22, true)).toBe(1);
  expect(v.getUint32(40, true)).toBe(6);
  expect(bytes.length).toBe(44 + 6);
});
