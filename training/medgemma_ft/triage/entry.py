"""Save the adapter as the job artifact. Evaluate in a fresh process after training."""
import os
import subprocess
import sys
from pathlib import Path
import torch

here = Path(__file__).resolve().parent
os.environ.update(TOKENIZERS_PARALLELISM="false", USE_HUB_KERNELS="0",
                  PYTORCH_CUDA_ALLOC_CONF="expandable_segments:True", ADAPTER_DIR="/opt/ml/model")
n = torch.cuda.device_count()
print('Training on',n,'GPUs',flush=True)
subprocess.run([sys.executable,'-m','torch.distributed.run',f'--nproc_per_node={n}','train.py'],
               cwd=here,check=True)
assert Path('/opt/ml/model/adapter_model.safetensors').stat().st_size > 0
print('Adapter saved. Starting blind evaluation.',flush=True)
result = subprocess.run([sys.executable,'eval_blind.py'],cwd=here)
if result.returncode:
    Path('/opt/ml/output/data/eval_error.txt').write_text(f'Evaluation failed: {result.returncode}')
    print('Evaluation failed. Retaining adapter for offline testing.',flush=True)
