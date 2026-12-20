"""Compare the fresh adapter against the same base on unseen records, without rule outputs."""
import json
import os
from collections import Counter
from pathlib import Path

CLASSES = ('REFER_URGENT', 'REFER_NOW', 'REFER_EVAL', 'TREAT', 'HOME_CARE')
CHECKS = {'RECHECK_BREATH_COUNT','RECHECK_SPO2','INCONSISTENT_ANSWERS','DISCUSS_WITH_MO','HISTORY_RISK'}


def parse(text, case):
    try:
        obj = json.loads(text)
        if not isinstance(obj, dict) or set(obj) != {'risk','checks','evidence'} or obj['risk'] not in CLASSES:
            return {}
        for k, allowed in [('checks',CHECKS),('evidence',set(case) | set(case['signs']))]:
            if not isinstance(obj[k],list) or not set(obj[k]) <= allowed or len(set(obj[k])) != len(obj[k]):
                return {}
        return obj if obj['evidence'] else {}
    except (ValueError, TypeError):
        return {}


def score(rows, outputs):
    assert len(rows) == len(outputs) > 0
    cm = {k:Counter() for k in CLASSES}
    count = Counter()
    for row, out in zip(rows, outputs):
        truth = json.loads(row['messages'][-1]['content'])
        obj = parse(out, json.loads(row['messages'][1]['content']))
        risk = truth['risk']
        pred = obj.get('risk','INVALID')
        cm[risk][pred] += 1
        count['valid'] += bool(obj)
        count['risk_correct'] += pred == risk
        if risk.startswith('REFER'):
            count['referrals'] += 1
            count['missed_or_invalid'] += not pred.startswith('REFER')
            count['lower_urgency_or_invalid'] += pred == 'INVALID' or CLASSES.index(pred) > CLASSES.index(risk)
        else:
            count['false_referrals'] += pred.startswith('REFER')
        for key in ['evidence','checks']:
            count[key+'_correct'] += bool(obj) and set(truth[key]) == set(obj[key])
    return dict(n=len(rows), confusion=cm, **count)


def main():
    import torch
    from peft import PeftModel
    from common import ADAPTER_DIR, hf_token, load_base, load_tokenizer, read_jsonl
    token = hf_token()
    tok = load_tokenizer(token)
    tok.padding_side = 'left'
    model = PeftModel.from_pretrained(load_base(token,device_map={'':0}), ADAPTER_DIR)
    model.eval()
    model.config.use_cache = True
    rows = read_jsonl('test')
    assert len(rows) == 200
    report = {}
    root = Path('/opt/ml/output/data')
    @torch.inference_mode()
    def evaluate(name):
        outputs = []
        batch = int(os.environ.get('EVAL_BATCH', '8'))
        for i in range(0,len(rows),batch):
            prompts = [tok.apply_chat_template(r['messages'][:-1], tokenize=False, add_generation_prompt=True)
                       for r in rows[i:i+batch]]
            enc = tok(prompts,return_tensors='pt',padding=True,add_special_tokens=False).to(model.device)
            out = model.generate(**enc, max_new_tokens=100, do_sample=False, pad_token_id=tok.pad_token_id)
            outputs.extend(tok.batch_decode(out[:,enc['input_ids'].shape[1]:],skip_special_tokens=True))
        report[name] = score(rows, outputs)
        print(name, report[name], flush=True)
        (root / (name+'.json')).write_text(json.dumps(outputs))
        (root / 'eval_results.json').write_text(json.dumps(report,indent=2))
    evaluate('fine_tuned')
    with model.disable_adapter():
        evaluate('base')


if __name__ == '__main__':
    main()
