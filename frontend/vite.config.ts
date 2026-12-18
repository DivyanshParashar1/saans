/// <reference types="vitest/config" />
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import { defineConfig, type Plugin } from "vite";

/**
 * onnxruntime-web (used by the voice-activity detector) loads `/vad/ort-wasm-simd-threaded.mjs` with a
 * dynamic import at runtime. The Vite dev server refuses to serve /public files as modules, so serve the
 * VAD scripts as-is here. Production builds copy public/ untouched and need nothing.
 */
function serveVadScripts(): Plugin {
  return {
    name: "serve-vad-scripts",
    apply: "serve",
    configureServer(server) {
      server.middlewares.use(async (req, res, next) => {
        const path = (req.url ?? "").split("?")[0];
        if (!path.startsWith("/vad/") || !/\.m?js$/.test(path) || path.includes("..")) return next();
        try {
          const body = await readFile(resolve(__dirname, "public", path.slice(1)));
          res.setHeader("Content-Type", "text/javascript");
          res.end(body);
        } catch {
          next();
        }
      });
    },
  };
}

export default defineConfig({
  plugins: [serveVadScripts(), react()],
  server: { port: 5173 },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test-setup.ts"],
    css: false,
  },
});
