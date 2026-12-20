"""Shared helpers for train.py and merge_eval.py (run inside the SageMaker training container)."""

from __future__ import annotations

import json
import os

import torch

BASE = os.environ.get("BASE_MODEL", "google/medgemma-2-E4B-it")
MODEL_CHANNEL = "/opt/ml/input/data/model"  # optional: base weights already in S3
ADAPTER_DIR = os.environ.get("ADAPTER_DIR", "/opt/ml/checkpoints/adapter")
PROJ = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")


def base_path() -> str:
    return MODEL_CHANNEL if os.path.isfile(os.path.join(MODEL_CHANNEL, "config.json")) else BASE


def hf_token() -> str | None:
    """HF token for the gated base model, from Secrets Manager (HF_TOKEN_SECRET) in this account. Never logged."""
    if base_path() == MODEL_CHANNEL:
        return None
    if os.environ.get("HF_TOKEN"):
        return os.environ["HF_TOKEN"]
    name = os.environ.get("HF_TOKEN_SECRET")
    if not name:
        return None
    import boto3

    region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "us-east-1"
    value = boto3.client("secretsmanager", region_name=region).get_secret_value(SecretId=name)["SecretString"].strip()
    if value.startswith("{"):
        data = json.loads(value)
        value = str(data.get("HF_TOKEN") or data.get("token") or next(iter(data.values()))).strip()
    os.environ["HF_TOKEN"] = value
    return value


def load_tokenizer(token):
    from transformers import AutoTokenizer

    tok = AutoTokenizer.from_pretrained(base_path(), token=token)
    if tok.pad_token_id is None:
        tok.pad_token = tok.eos_token
    return tok


def load_base(token, device_map=None, four_bit: bool = False):
    """Load the full checkpoint (keeping vision/audio towers so the merged model is a drop-in for vLLM).

    four_bit: QLoRA (NF4 base weights, bf16 compute) for 24 GB GPUs; the bf16 model alone is ~16 GB.
    """
    import transformers

    # use_kernels=False: no hub kernel downloads (4 ranks at once get HTTP 429 from the Hub)
    kw = dict(token=token, dtype=torch.bfloat16, device_map=device_map, use_kernels=False)
    if four_bit:
        kw["quantization_config"] = transformers.BitsAndBytesConfig(
            load_in_4bit=True,
            bnb_4bit_quant_type="nf4",
            bnb_4bit_use_double_quant=True,
            bnb_4bit_compute_dtype=torch.bfloat16,
            llm_int8_skip_modules=["vision_tower", "audio_tower", "embed_vision", "embed_audio", "lm_head"],
        )
    last = None
    for cls_name in ("AutoModelForImageTextToText", "AutoModelForCausalLM"):
        cls = getattr(transformers, cls_name, None)
        if cls is None:
            continue
        try:
            model, info = cls.from_pretrained(base_path(), output_loading_info=True, **kw)
        except (ValueError, KeyError) as e:
            print(f"{cls_name} failed: {str(e)[:300]}", flush=True)
            last = e
            import gc

            gc.collect()
            torch.cuda.empty_cache()  # a failed attempt can leave its weights on the GPU
            continue
        missing = [k for k in info.get("missing_keys", []) if "lm_head" not in k]
        if missing:
            raise RuntimeError(f"{cls_name}: {len(missing)} weights not in checkpoint, e.g. {missing[:5]}")
        print(f"loaded {base_path()} with {cls_name} ({type(model).__name__})", flush=True)
        model.config.use_cache = False
        return model
    raise RuntimeError(f"could not load {base_path()}: {last}")


def lora_targets(model) -> list[str]:
    """Full names of the language model's attention and MLP linear layers (not the vision/audio towers)."""
    names = [n for n, m in model.named_modules() if isinstance(m, torch.nn.Linear) and n.split(".")[-1] in PROJ]
    lang = [n for n in names if "language_model" in n]
    if lang:
        return lang
    return [n for n in names if not any(t in n for t in ("vision", "audio", "multi_modal", "embed_"))]


def read_jsonl(channel: str) -> list[dict]:
    d = f"/opt/ml/input/data/{channel}"
    rows = []
    for f in sorted(os.listdir(d)):
        if f.endswith(".jsonl"):
            with open(os.path.join(d, f)) as fh:
                rows += [json.loads(line) for line in fh if line.strip()]
    return rows
