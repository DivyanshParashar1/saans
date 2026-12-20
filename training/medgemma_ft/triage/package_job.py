"""Package an isolated variant of the existing trainer for short QLoRA runs."""
import io
from pathlib import Path
import sys
import tarfile

here = Path(__file__).resolve().parent
with tarfile.open(sys.argv[1], 'w:gz') as archive:
    for path in [here / 'entry.py', here / 'eval_blind.py', here.parent / 'common.py',
                 here.parent / 'requirements.txt', here.parent / 'train.py']:
        src = path.read_text()
        if path.name == 'train.py':
            # Avoid optimizer snapshots and checkpoint reloads on the small GPUs.
            for old, new in [
                ('ids = ids[:MAX_LEN]', 'assert len(pids) < len(ids) <= MAX_LEN, "invalid length"'),
                ('save_strategy="steps"', 'save_strategy="no"'),
                ('load_best_model_at_end=not four_bit','load_best_model_at_end=False'),
                ('warmup_steps=20', 'warmup_steps=6'),
                ('logging_steps=10', 'logging_steps=5'),
                ('eval_strategy="steps"', 'prediction_loss_only=True, eval_strategy="epoch"'),
            ]:
                assert src.count(old) == 1
                src = src.replace(old,new)
        if path.suffix == '.py':
            compile(src, path.name, 'exec')
        data = src.encode()
        info = tarfile.TarInfo(path.name)
        info.size = len(data)
        archive.addfile(info, io.BytesIO(data))
