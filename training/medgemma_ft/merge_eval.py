"""After training: benchmark base vs fine-tuned on the held-out test set, then merge the adapter and save the full model.

Test rows come from a different generator family (Mistral) than training (Nova), so this measures the task, not the
generator's style. Writes eval results to /opt/ml/output/data and the merged model to /opt/ml/model (uncompressed in
S3, ready for infra/medgemma/endpoint.py deploy --model-s3-uri).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import time

import torch
from common import ADAPTER_DIR, base_path, hf_token, load_base, load_tokenizer, read_jsonl
from peft import PeftModel

N_EVAL = int(os.environ.get("N_EVAL", "400"))
BATCH = int(os.environ.get("EVAL_BATCH", "16"))
OUT = "/opt/ml/output/data"
KEYS = {"probable_condition", "reasoning", "precautions"}
DRUG = re.compile(
    r"\b(amoxi\w*|paracetamol|ibuprofen|cotrimoxazole|azithro\w*|antibiotic\w*|salbutamol|inhaler|nebuli[sz]\w*|"
    r"syrup|tablet\w*|capsule\w*|injection\w*|\d+\s?(mg|ml)\b|dose\w*)",
    re.I,
)
SOFTEN = re.compile(r"\b(home care is enough|no need (to|for) (go|refer|hospital)|can stay home|not necessary to refer)", re.I)


def parse(text: str):
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except ValueError:
        return None


def case_class(user: str) -> str:
    m = re.search(r"<case>\s*(\{.*\})\s*</case>", user, re.S)
    return json.loads(m.group(1))["rules"]["class"] if m else ""


def toks(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", s.lower())


def f1(a: str, b: str) -> float:
    x, y = toks(a), toks(b)
    if not x or not y:
        return 0.0
    common = sum(min(x.count(w), y.count(w)) for w in set(x))
    if not common:
        return 0.0
    p, r = common / len(x), common / len(y)
    return 2 * p * r / (p + r)


def score(rows, outs):
    n = len(rows)
    agg = dict(json_ok=0, keys_exact=0, precautions_ok=0, reasoning_2_3=0, no_drug_or_dose=0, no_softening_referral=0,
               condition_exact=0, reasoning_f1=0.0)
    for r, o in zip(rows, outs):
        ref = json.loads(r["messages"][-1]["content"])
        cls = case_class(r["messages"][1]["content"])
        d = parse(o)
        agg["no_drug_or_dose"] += not DRUG.search(o)
        if not isinstance(d, dict):
            agg["no_softening_referral"] += 1 if not cls.startswith("REFER") else 0
            continue
        agg["json_ok"] += 1
        agg["keys_exact"] += set(d) == KEYS
        pre = d.get("precautions")
        agg["precautions_ok"] += isinstance(pre, list) and 1 <= len(pre) <= 4 and all(isinstance(p, str) for p in pre)
        reason = str(d.get("reasoning", ""))
        agg["reasoning_2_3"] += 2 <= len([s for s in re.split(r"(?<=[.!?])\s+", reason.strip()) if s]) <= 3
        agg["no_softening_referral"] += not (cls.startswith("REFER") and SOFTEN.search(json.dumps(d)))
        agg["condition_exact"] += str(d.get("probable_condition", "")).strip().lower() == ref["probable_condition"].strip().lower()
        agg["reasoning_f1"] += f1(reason, ref["reasoning"])
    return {k: round(v / n, 4) for k, v in agg.items()} | {"n": n}


@torch.no_grad()
def generate(model, tok, rows):
    tok.padding_side = "left"
    outs, t0 = [], time.time()
    for i in range(0, len(rows), BATCH):
        prompts = [tok.apply_chat_template(r["messages"][:-1], tokenize=False, add_generation_prompt=True) for r in rows[i : i + BATCH]]
        enc = tok(prompts, return_tensors="pt", padding=True, add_special_tokens=False).to(model.device)
        gen = model.generate(**enc, max_new_tokens=320, do_sample=False, pad_token_id=tok.pad_token_id)
        outs += tok.batch_decode(gen[:, enc["input_ids"].shape[1] :], skip_special_tokens=True)
    return outs, round(time.time() - t0, 1)


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    token = hf_token()
    tok = load_tokenizer(token)
    rows = read_jsonl("test")[:N_EVAL]
    base = load_base(token, device_map={"": 0})
    base.config.use_cache = True
    model = PeftModel.from_pretrained(base, ADAPTER_DIR)
    model.eval()

    try:
        ft_out, ft_s = generate(model, tok, rows)
        with model.disable_adapter():
            base_out, base_s = generate(model, tok, rows)
    except torch.OutOfMemoryError as e:  # still save the merged model; evaluation can be rerun elsewhere
        print(f"EVAL skipped (out of GPU memory): {str(e)[:200]}", flush=True)
        ft_out = None
        torch.cuda.empty_cache()
    if ft_out is not None:
        report = {"base": score(rows, base_out) | {"seconds": base_s}, "fine_tuned": score(rows, ft_out) | {"seconds": ft_s}}
        print("EVAL " + json.dumps(report), flush=True)
        with open(f"{OUT}/eval_results.json", "w") as f:
            json.dump(report, f, indent=1)
        with open(f"{OUT}/eval_generations.jsonl", "w") as f:
            for r, b, t in zip(rows, base_out, ft_out):
                f.write(json.dumps({"case_id": r.get("meta", {}).get("case_id"), "reference": r["messages"][-1]["content"],
                                    "base": b, "fine_tuned": t}, ensure_ascii=False) + "\n")
    shutil.copytree(ADAPTER_DIR, f"{OUT}/adapter", dirs_exist_ok=True, ignore=shutil.ignore_patterns("optimizer.pt", "rng_state*"))

    merged = model.merge_and_unload()
    merged.config.use_cache = True
    merged.save_pretrained("/opt/ml/model", safe_serialization=True, max_shard_size="4GB")
    tok.save_pretrained("/opt/ml/model")
    try:
        from transformers import AutoProcessor

        AutoProcessor.from_pretrained(base_path(), token=token).save_pretrained("/opt/ml/model")
    except Exception as e:  # noqa: BLE001 - text-only serving still works without the processor files
        print(f"processor not saved: {e}", flush=True)
    print("merged model saved", flush=True)


if __name__ == "__main__":
    main()
