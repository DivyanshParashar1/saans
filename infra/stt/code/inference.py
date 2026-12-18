"""SageMaker handler: speech to text on CPU. Hindi with AI4Bharat IndicConformer (600M multilingual),
English with a small Whisper English model (IndicConformer has no English).

Requests:
- ``application/json``: ``{"language": "en" | "hi", "audioBase64": "<WAV>"}``
- ``audio/wav`` body: Hindi (kept for older callers)
Audio: mono 16-bit PCM WAV, any rate 8-48 kHz (resampled to 16 kHz here), at most 30 s.
Response: ``{"text": "...", "language": "hi", "model": "indicconformer", "seconds": 3.2, "ms": 840}``.

The weights are downloaded from Hugging Face when the endpoint starts. The token is read from Secrets Manager
(``HF_SECRET_ID``), so it never appears in the endpoint's settings. ``HF_REVISION`` pins the exact commit whose
weights were tested; the model code itself is a reviewed copy in ``indic_asr.py`` (no remote code runs).
"""

from __future__ import annotations

import io
import json
import logging
import os
import time
import wave

import numpy as np

log = logging.getLogger("saans-stt")

MODEL_ID = os.environ.get("HF_MODEL_ID", "ai4bharat/indic-conformer-600m-multilingual")
REVISION = os.environ.get("HF_REVISION") or None
LANGUAGE = os.environ.get("STT_LANGUAGE", "hi")
DECODER = os.environ.get(
    "STT_DECODER", "rnnt"
)  # "rnnt" (more accurate) or "ctc" (faster)
RATE = 16000
MAX_SECONDS = 30.0
CACHE_DIR = os.environ.get("HF_CACHE_DIR", "/tmp/hf")
# English: a Whisper English-only model (Apache-2.0 / MIT), pinned like the Hindi one. Empty = no English.
EN_MODEL_ID = os.environ.get("EN_MODEL_ID", "openai/whisper-base.en")
EN_REVISION = os.environ.get("EN_REVISION") or None


def _hf_token() -> str | None:
    secret_id = os.environ.get("HF_SECRET_ID")
    if not secret_id:
        return os.environ.get("HF_TOKEN")
    import boto3

    raw = (
        boto3.client("secretsmanager")
        .get_secret_value(SecretId=secret_id)["SecretString"]
        .strip()
    )
    if raw.startswith("{"):
        data = json.loads(raw)
        raw = next(
            (v for v in data.values() if isinstance(v, str) and v.startswith("hf_")), ""
        )
    return raw or None


def model_fn(model_dir: str):
    import sys

    import torch
    from huggingface_hub import snapshot_download

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from indic_asr import (  # reviewed copy of the repo's model code
        IndicASRConfig,
        IndicASRModel,
    )

    torch.set_num_threads(max(1, os.cpu_count() or 1))
    started = time.monotonic()
    path = snapshot_download(MODEL_ID, revision=REVISION, token=_hf_token(), cache_dir=CACHE_DIR)
    with open(os.path.join(path, "config.json")) as f:
        cfg = {k: v for k, v in json.load(f).items() if k != "auto_map"}
    model = IndicASRModel(IndicASRConfig(ts_folder=path, **cfg))
    model.eval()
    log.info("loaded %s@%s in %.1fs", MODEL_ID, REVISION, time.monotonic() - started)
    # Warm up so the first real request is not slow.
    model(torch.zeros(1, RATE, dtype=torch.float32), LANGUAGE, DECODER)
    models = {"hi": model}
    if EN_MODEL_ID:
        models["en"] = _load_whisper()
    return models


def _load_whisper():
    import torch
    from transformers import WhisperForConditionalGeneration, WhisperProcessor

    started = time.monotonic()
    proc = WhisperProcessor.from_pretrained(EN_MODEL_ID, revision=EN_REVISION, cache_dir=CACHE_DIR)
    model = WhisperForConditionalGeneration.from_pretrained(
        EN_MODEL_ID, revision=EN_REVISION, cache_dir=CACHE_DIR, dtype=torch.float32
    ).eval()
    log.info("loaded %s@%s in %.1fs", EN_MODEL_ID, EN_REVISION, time.monotonic() - started)
    pair = (proc, model)
    _whisper(pair, np.zeros(RATE, dtype=np.float32))  # warm up
    return pair


def _whisper(pair, pcm: np.ndarray) -> str:
    import torch

    proc, model = pair
    feats = proc(pcm, sampling_rate=RATE, return_tensors="pt").input_features
    with torch.inference_mode():
        ids = model.generate(feats, max_new_tokens=128)
    return proc.batch_decode(ids, skip_special_tokens=True)[0]


def read_wav(body: bytes) -> tuple[np.ndarray, float]:
    """Mono 16-bit PCM WAV to float32 at 16 kHz."""
    with wave.open(io.BytesIO(body)) as w:
        if w.getnchannels() != 1 or w.getsampwidth() != 2:
            raise ValueError("audio must be mono 16-bit PCM WAV")
        rate, frames = w.getframerate(), w.readframes(w.getnframes())
    pcm = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    seconds = len(pcm) / rate
    if seconds > MAX_SECONDS:
        raise ValueError(f"audio is longer than {MAX_SECONDS:.0f} seconds")
    if rate != RATE:
        n = round(len(pcm) * RATE / rate)
        pcm = np.interp(
            np.linspace(0, len(pcm) - 1, n), np.arange(len(pcm)), pcm
        ).astype(np.float32)
    return pcm, seconds


def input_fn(body, content_type: str):
    # SageMaker hands JSON bodies over as str and audio as bytes.
    raw = body.encode() if isinstance(body, str) else bytes(body)
    if content_type.split(";")[0].strip() == "application/json":
        import base64

        req = json.loads(raw)
        language = req.get("language", LANGUAGE)
        if language not in ("hi", "en"):
            raise ValueError("language must be 'hi' or 'en'")
        pcm, seconds = read_wav(base64.b64decode(req["audioBase64"], validate=True))
        return pcm, seconds, language
    if content_type not in (
        "audio/wav",
        "audio/x-wav",
        "audio/wave",
        "application/octet-stream",
    ):
        raise ValueError(f"unsupported content type {content_type}")
    pcm, seconds = read_wav(raw)
    return pcm, seconds, LANGUAGE


def predict_fn(data, models):
    import torch

    pcm, seconds, language = data
    started = time.monotonic()
    if language == "en":
        if "en" not in models:
            raise ValueError("English speech-to-text is not enabled on this endpoint")
        text, name = _whisper(models["en"], pcm), EN_MODEL_ID.split("/")[-1]
    else:
        with torch.inference_mode():
            text = models["hi"](torch.from_numpy(pcm).unsqueeze(0), language, DECODER)
        if isinstance(text, list | tuple):
            text = text[0] if text else ""
        name = "indicconformer"
    return {
        "text": str(text).strip(),
        "language": language,
        "model": name,
        "seconds": round(seconds, 2),
        "ms": int((time.monotonic() - started) * 1000),
    }


def output_fn(prediction, accept: str):
    return json.dumps(prediction, ensure_ascii=False), "application/json"
