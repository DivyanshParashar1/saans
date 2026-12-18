// Copies the voice-activity-detection assets out of node_modules into public/vad/ so the app serves them
// itself (no CDN): the Silero model, the audio worklet, and the onnxruntime-web WASM runtime.
// Runs before `dev` and `build` (see package.json); public/vad is git-ignored.
import { copyFileSync, mkdirSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const out = join(root, "public", "vad");
const vadDist = join(join(root, "node_modules", "@ricky0123", "vad-web"), "dist");
const ortDist = join(join(root, "node_modules", "onnxruntime-web"), "dist");

mkdirSync(out, { recursive: true });
const files = [
  [vadDist, "silero_vad_v5.onnx"],
  [vadDist, "vad.worklet.bundle.min.js"],
  [ortDist, "ort-wasm-simd-threaded.mjs"],
  [ortDist, "ort-wasm-simd-threaded.wasm"],
];
for (const [dir, name] of files) copyFileSync(join(dir, name), join(out, name));
console.log(`copied ${files.length} VAD assets to public/vad`);
