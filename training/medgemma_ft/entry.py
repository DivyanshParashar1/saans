"""SageMaker entry point: torchrun train.py on every GPU, then merge_eval.py on one GPU."""

import os
import subprocess
import sys

import torch

here = os.path.dirname(os.path.abspath(__file__))
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")
os.environ.setdefault("USE_HUB_KERNELS", "0")
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")
gpus = torch.cuda.device_count()
print(f"GPUs: {gpus}", flush=True)
if os.environ.get("MODE") != "merge_only":  # merge_only: adapter comes from the "adapter" channel
  subprocess.run(
    [sys.executable, "-m", "torch.distributed.run", f"--nproc_per_node={gpus}", os.path.join(here, "train.py")],
    check=True,
    cwd=here,
)
subprocess.run([sys.executable, os.path.join(here, "merge_eval.py")], check=True, cwd=here)
