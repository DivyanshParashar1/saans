"""Run the speech-to-text models on this machine for local development (no SageMaker, no cost).

It loads the same handler the SageMaker endpoint runs (``code/inference.py``: IndicConformer for Hindi,
Whisper base.en for English) and serves it over HTTP:

    POST /transcribe   {"language": "en" | "hi", "audioBase64": "<16-bit mono WAV>"}
    -> {"text": "...", "language": "hi", "model": "indicconformer", "seconds": 2.1, "ms": 420}

Then point the backend at it with ``STT_URL=http://localhost:8100`` in backend/.env.

Needs code/requirements.txt installed in the Python that runs this, and an AWS session for the Hugging Face
token (Secrets Manager ``saans/hf-token``) unless the weights are already in the cache:

    python infra/stt/serve_local.py --cache-dir ~/.cache/saans-stt
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).parent
HI_REVISION = "2a77d305038dfc502fd9464e7d028b90381976cb"  # the reviewed IndicConformer commit
EN_REVISION = "911407f4214e0e1d82085af863093ec0b66f9cd6"  # whisper-base.en


def load_handler(cache_dir: str, profile: str, region: str):
    os.environ.setdefault("HF_REVISION", HI_REVISION)
    os.environ.setdefault("EN_REVISION", EN_REVISION)
    os.environ.setdefault("HF_SECRET_ID", "saans/hf-token")
    os.environ.setdefault("AWS_PROFILE", profile)
    os.environ.setdefault("AWS_DEFAULT_REGION", region)
    os.environ["HF_CACHE_DIR"] = cache_dir
    spec = importlib.util.spec_from_file_location("stt_inference", HERE / "code" / "inference.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    t = time.time()
    models = mod.model_fn(str(HERE / "code"))
    print(f"models loaded in {time.time() - t:.0f}s: {sorted(models)}", flush=True)
    return mod, models


def make_server(mod, models, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802 - http.server API
            if self.path != "/transcribe":
                return self._send(404, {"error": "not found"})
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            try:
                data = mod.input_fn(body, "application/json")
                out = mod.predict_fn(data, models)
            except (ValueError, KeyError) as e:
                return self._send(400, {"error": str(e)})
            except Exception as e:  # noqa: BLE001 - report, keep serving
                return self._send(500, {"error": f"transcription failed: {e}"})
            print(f"[{out['language']}] {out['ms']} ms: {out['text']}", flush=True)
            self._send(200, out)

        def do_GET(self):  # noqa: N802
            self._send(200, {"ok": True, "languages": sorted(models)})

        def _send(self, code: int, payload: dict) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):  # quiet; transcripts are printed above
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main(argv=None) -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--port", type=int, default=8100)
    p.add_argument("--cache-dir", default=str(Path.home() / ".cache" / "saans-stt"))
    p.add_argument("--profile", default="saans")
    p.add_argument("--region", default="ap-southeast-2")
    args = p.parse_args(argv)
    mod, models = load_handler(args.cache_dir, args.profile, args.region)
    server = make_server(mod, models, args.port)
    print(f"speech-to-text on http://localhost:{args.port}/transcribe", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
