"""Build a reproducible, synthetic, blinded protocol-prediction experiment. Never for clinical use."""
import json
import random
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "datagen"))
from rules import (DANGER_SIGNS, INFANT_SIGNS, RED_FLAGS, Findings, classify,
                   apply_history_caution, fast_breathing_threshold)

SYSTEM = (
    "Predict the Saans protocol category from a complete synthetic child record for worker review. "
    "Return JSON only: risk (REFER_URGENT, REFER_NOW, REFER_EVAL, TREAT or HOME_CARE), "
    "evidence (list of decisive input field names), checks (list of applicable codes from "
    "RECHECK_BREATH_COUNT, RECHECK_SPO2, INCONSISTENT_ANSWERS, HISTORY_RISK, DISCUSS_WITH_MO). "
    "Only positive signs are listed. No diagnosis or treatment advice."
)
CLASSES = ('REFER_URGENT', 'REFER_NOW', 'REFER_EVAL', 'TREAT', 'HOME_CARE')
SPLITS = {'train': 300, 'val': 20, 'test_synthetic': 40}


def compact(case):
    """Allow only complete synthetic measurements, flags and known history. Discard rule traces."""
    age = case['age_months']
    fields = {k: m['value'] for k, m in case['findings'].items()}
    groups = {'danger_signs': DANGER_SIGNS, 'red_flags': RED_FLAGS}
    if age < 2:
        groups['infant_signs'] = INFANT_SIGNS
    flags = {}
    for group, keys in groups.items():
        for key in keys:
            value = fields[group + '.' + key]
            if type(value) is not bool:
                raise ValueError(key)
        flags[group] = sorted(k for k in keys if fields[group + '.' + k])
    history = sorted(s.removeprefix('known condition: ') for s in case['history'])
    assert set(history) <= {'heart_disease','premature','previous_pneumonia_admission','severe_malnutrition_history'}
    measures = {k: fields[k] for k in ('breath_rate','spo2','cough_days','temp_c','weight_kg','chest_indrawing')}
    f = Findings.from_dict(dict(age_months=age, **measures, **flags))
    record = dict(age_months=age, sex=case['sex'], **measures,
                  signs=sorted(k for keys in flags.values() for k in keys), history=history)
    return record, f


def target(f, history):
    result = apply_history_caution(classify(f), history)
    threshold = fast_breathing_threshold(f.age_months)
    primary = result.fired[0].order
    infant = set(f.infant_signs) | (f.danger_signs & {'convulsions','cannot_drink_or_feed'})
    if f.chest_indrawing:
        infant.add('chest_indrawing')
    if f.breath_rate >= threshold:
        infant.add('breath_rate')
    evidence = {1: sorted(f.red_flags), 2: ['age_months', *sorted(infant)],
                3: sorted(f.danger_signs), 4: ['chest_indrawing'], 5: ['spo2'],
                6: ['age_months','breath_rate'],
                7: ['age_months','breath_rate','chest_indrawing','cough_days','signs','spo2'],
                8: ['cough_days']}[primary]
    checks = []
    if abs(f.breath_rate - threshold) <= 2:
        checks.append('RECHECK_BREATH_COUNT')
    if 90 <= f.spo2 <= 93:
        checks.append('RECHECK_SPO2')
    if (('cyanosis' in f.red_flags and f.spo2 >= 95) or
            (('altered_sensorium' in f.red_flags) != ('lethargic_or_unconscious' in f.danger_signs))):
        checks.append('INCONSISTENT_ANSWERS')
    if 'previous_pneumonia_admission' in history:
        checks.append('HISTORY_RISK')
    if result.discuss_with_mo:
        checks.append('DISCUSS_WITH_MO')
    return dict(risk=result.cls.value, evidence=evidence, checks=checks)


def dump(obj):
    return json.dumps(obj, separators=(',', ':'), allow_nan=False)


def build(source, out):
    pools = defaultdict(list)
    rng = random.Random(1717)
    for line in source.open():
        raw = json.loads(line)
        meta = raw['meta']
        case = json.loads(raw['messages'][1]['content'].split('<case>')[1].split('</case>')[0])
        record, f = compact(case)
        label = target(f, record['history'])
        assert label['risk'] == meta['class'] == case['rules']['class']
        assert not any(s in dump(record) for s in (*CLASSES, 'rules', 'fired', 'class', 'case_id'))
        messages = [dict(role='system', content=SYSTEM), dict(role='user', content=dump(record)),
                    dict(role='assistant', content=dump(label))]
        # Deduplicate even when sex, temperature and weight vary but protocol inputs match.
        signature = dump({k:v for k,v in record.items() if k not in ('sex','temp_c','weight_kg')})
        pools[meta['split'],label['risk'],meta['boundary']].append((signature, messages))
    seen = set()
    for split in ('test_synthetic','val','train'):
        count = SPLITS[split]
        rows = []
        for cls in CLASSES:
            for boundary, n in [(True, count*3//10), (False, count-count*3//10)]:
                pool = pools[split,cls,boundary]
                rng.shuffle(pool)
                while n:
                    key, messages = pool.pop()
                    if key in seen:
                        continue
                    seen.add(key)
                    rows.append(dict(messages=messages))
                    n -= 1
        rng.shuffle(rows)
        out.mkdir(parents=True, exist_ok=True)
        filename = 'test' if split == 'test_synthetic' else split
        (out / (filename + '.jsonl')).write_text(''.join(dump(row)+'\n' for row in rows))
        print(filename, len(rows), 'max chars',max(len(dump(row)) for row in rows))
    assert len(seen) == 1800


if __name__ == '__main__':
    build(HERE.parent / 'data.jsonl', Path(sys.argv[1]))
