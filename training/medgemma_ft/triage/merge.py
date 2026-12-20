"""Merge the tested adapter with its base in a fresh SageMaker job for vLLM serving."""
from pathlib import Path
import json
import torch
from huggingface_hub import snapshot_download
from peft import PeftModel
from common import BASE, hf_token, load_base, load_tokenizer

adapter = Path('/opt/ml/input/data/adapter')
target = Path('/opt/ml/model')
assert json.loads((adapter/'adapter_config.json').read_text())['base_model_name_or_path'] == BASE
token = hf_token()
tok = load_tokenizer(token)
base = load_base(token, device_map={'': 0 if torch.cuda.is_available() else 'cpu'})
model = PeftModel.from_pretrained(base, str(adapter))
print('Merging tested adapter', flush=True)
merged = model.merge_and_unload(safe_merge=True)
merged.config.use_cache = True
merged.save_pretrained(target, safe_serialization=True, max_shard_size='4GB')
tok.save_pretrained(target)
# vLLM initializes the multimodal processor even when the client only sends text.
snapshot_download(BASE, token=token, local_dir=target,
                  allow_patterns=["*processor*.json", "*extractor*.json"])
assert any(target.glob("*processor*.json")), "Base model processor metadata missing"
assert (target/'model.safetensors.index.json').exists()
print('Saved merged model', flush=True)
