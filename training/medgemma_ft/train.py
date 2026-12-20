"""LoRA fine-tune of MedGemma 2 E4B on the advisory clinical-opinion task. Runs under torchrun (one process per GPU).

Data: JSONL rows {"messages": [system, user, assistant]} in the SageMaker channels ``train`` and ``val``.
Loss is on the assistant answer only. The adapter is saved to ADAPTER_DIR for merge_eval.py.
"""

from __future__ import annotations

import json
import os
import sys

import torch
from common import BASE, ADAPTER_DIR, hf_token, load_base, load_tokenizer, lora_targets, read_jsonl
from peft import LoraConfig, get_peft_model
from transformers import Trainer, TrainingArguments

MAX_LEN = int(os.environ.get("MAX_LEN", "1280"))


def encode(tok, messages):
    full = tok.apply_chat_template(messages, tokenize=False)
    prompt = tok.apply_chat_template(messages[:-1], tokenize=False, add_generation_prompt=True)
    ids = tok(full, add_special_tokens=False).input_ids
    pids = tok(prompt, add_special_tokens=False).input_ids
    if ids[: len(pids)] != pids:
        raise ValueError("chat template prompt is not a prefix of the full conversation")
    ids = ids[:MAX_LEN]
    labels = [-100] * min(len(pids), len(ids)) + ids[len(pids) :]
    return {"input_ids": ids, "labels": labels}


class Collator:
    def __init__(self, pad_id: int):
        self.pad_id = pad_id

    def __call__(self, batch):
        n = max(len(b["input_ids"]) for b in batch)
        ids = torch.full((len(batch), n), self.pad_id, dtype=torch.long)
        lab = torch.full((len(batch), n), -100, dtype=torch.long)
        att = torch.zeros((len(batch), n), dtype=torch.long)
        for i, b in enumerate(batch):  # right padding for training
            k = len(b["input_ids"])
            ids[i, :k] = torch.tensor(b["input_ids"])
            lab[i, :k] = torch.tensor(b["labels"])
            att[i, :k] = 1
        return {"input_ids": ids, "labels": lab, "attention_mask": att}


class ListDataset(torch.utils.data.Dataset):
    def __init__(self, rows):
        self.rows = rows

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        return self.rows[i]


def main() -> None:
    rank = int(os.environ.get("RANK", "0"))
    token = hf_token()
    tok = load_tokenizer(token)
    train = [encode(tok, r["messages"]) for r in read_jsonl("train")]
    val = [encode(tok, r["messages"]) for r in read_jsonl("val")]
    if rank == 0:
        print(f"train {len(train)} val {len(val)} max_len {max(len(x['input_ids']) for x in train)}", flush=True)

    local = int(os.environ.get("LOCAL_RANK", "0"))
    torch.cuda.set_device(local)  # every rank allocates on its own GPU only
    four_bit = os.environ.get("LOAD_4BIT") == "1"
    if os.environ.get("AUTO_SIZE") == "1":  # pick precision and batch from this machine's GPUs; effective batch 32
        mem = torch.cuda.get_device_properties(local).total_memory
        big = mem >= 30e9  # bf16 model is ~16 GB; 30 GB+ GPUs skip bitsandbytes (crashed on g7)
        four_bit = not big
        batch = 4 if mem >= 45e9 else 2
        world = int(os.environ.get("WORLD_SIZE", "1"))
        os.environ.update(BATCH=str(batch), EVAL_BATCH_TRAIN=str(batch), GRAD_ACC=str(max(1, 32 // (batch * world))))
        if rank == 0:
            print(f"auto size: {world} GPUs x {mem / 1e9:.0f} GB -> {'QLoRA 4-bit' if four_bit else 'bf16 LoRA'}, "
                  f"batch {batch}, grad_acc {os.environ['GRAD_ACC']}", flush=True)
    # No prepare_model_for_kbit_training: it would upcast the large per-layer embeddings to fp32.
    model = load_base(token, device_map={"": local}, four_bit=four_bit)
    targets = lora_targets(model)
    if rank == 0:
        print(f"LoRA on {len(targets)} linear layers, e.g. {targets[:3]}", flush=True)
    cfg = LoraConfig(
        r=int(os.environ.get("LORA_R", "64")),
        lora_alpha=int(os.environ.get("LORA_ALPHA", "128")),
        lora_dropout=0.05,
        target_modules=targets,
        bias="none",
        task_type="CAUSAL_LM",
    )
    model = get_peft_model(model, cfg)
    model.enable_input_require_grads()
    if rank == 0:
        model.print_trainable_parameters()

    args = TrainingArguments(
        output_dir="/opt/ml/checkpoints",
        num_train_epochs=float(os.environ.get("EPOCHS", "2")),
        per_device_train_batch_size=int(os.environ.get("BATCH", "4")),
        per_device_eval_batch_size=int(os.environ.get("EVAL_BATCH_TRAIN", "4")),
        gradient_accumulation_steps=int(os.environ.get("GRAD_ACC", "2")),
        learning_rate=float(os.environ.get("LR", "1e-4")),
        lr_scheduler_type="cosine",
        warmup_steps=20,
        weight_decay=0.0,
        bf16=True,
        gradient_checkpointing=True,
        gradient_checkpointing_kwargs={"use_reentrant": False},
        logging_steps=10,
        eval_strategy="steps",
        eval_steps=int(os.environ.get("EVAL_STEPS", "100")),
        save_strategy="steps",
        save_steps=int(os.environ.get("EVAL_STEPS", "100")),
        save_total_limit=2,
        load_best_model_at_end=not four_bit,  # reloading the best checkpoint OOMs on 24 GB GPUs
        metric_for_best_model="eval_loss",
        greater_is_better=False,
        ddp_find_unused_parameters=True,  # shared-KV layers can leave some k/v adapters unused
        dataloader_num_workers=2,
        report_to=[],
        remove_unused_columns=False,
        seed=17,
    )
    trainer = Trainer(
        model=model,
        args=args,
        train_dataset=ListDataset(train),
        eval_dataset=ListDataset(val),
        data_collator=Collator(tok.pad_token_id),
    )
    trainer.train()
    metrics = trainer.evaluate()
    if rank == 0:
        trainer.model.save_pretrained(ADAPTER_DIR)
        tok.save_pretrained(ADAPTER_DIR)
        hist = [h for h in trainer.state.log_history]
        os.makedirs("/opt/ml/output/data", exist_ok=True)
        with open("/opt/ml/output/data/train_log.json", "w") as f:
            json.dump({"final_eval": metrics, "history": hist, "base": BASE, "lora_targets": len(targets)}, f, indent=1)
        print(f"final eval {metrics}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
