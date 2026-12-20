"""Offline experiment checks. Run with the project's backend environment."""
import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from eval_blind import parse, score
from prepare import CLASSES, DANGER_SIGNS, HERE, INFANT_SIGNS, RED_FLAGS, SYSTEM, build

sys.path.insert(0, str(HERE.parents[2] / 'backend'))
from saans.agents.assessment import compute_escalations, run_rules
from saans.models.people import Child
from saans.models.visit import Visit


def backend_targets(c):
    def m(value, source='MANUAL'):
        return dict(value=value,source=source)
    groups = {'danger_signs': DANGER_SIGNS, 'red_flags': RED_FLAGS}
    age = c['age_months']
    if age < 2:
        groups['infant_signs'] = INFANT_SIGNS
    fields = {k:m(c[k]) for k in ('spo2','weight_kg','temp_c','cough_days','breath_rate','chest_indrawing')}
    fields.update({g:{s:m(s in c['signs'], 'WORKER_OBSERVED') for s in keys} for g,keys in groups.items()})
    child = Child(child_id='child', caregiver_id='test', name='Synthetic', sex=c['sex'],
                  date_of_birth=date(2026-(age+11)//12,(-age)%12+1,1),
                  conditions=[dict(code=k,source='CAREGIVER_REPORTED') for k in c['history']])
    visit = Visit(child_id='child', caregiver_id='test', worker_id='test', facility_id='test',
                  visit_date=date(2026,1,1), age_months=age, findings=fields)
    rules,_ = run_rules(visit, child)
    return rules.cls.value, {e.code.value for e in compute_escalations(visit,child,rules)}


def test_experiment(tmp_path):
    build(HERE.parent / 'data.jsonl', tmp_path)
    seen = set()
    for name, per_class in [('train',300),('val',20),('test',40)]:
        rows = [json.loads(line) for line in (tmp_path / (name+'.jsonl')).read_text().splitlines()]
        counts = Counter()
        for row in rows:
            system,user,assistant = row['messages']
            assert [m['role'] for m in row['messages']] == ['system','user','assistant']
            assert system['content'] == SYSTEM
            case = json.loads(user['content'])
            assert set(case) == {'age_months','sex','signs','history','breath_rate','spo2',
                                 'cough_days','temp_c','weight_kg','chest_indrawing'}
            key = tuple((k,str(v)) for k,v in sorted(case.items()) if k not in {'sex','temp_c','weight_kg'})
            assert key not in seen
            seen.add(key)
            t = parse(assistant['content'],case)
            assert (t['risk'],set(t['checks'])) == backend_targets(case)
            counts[t['risk']] += 1
        assert counts == {k:per_class for k in CLASSES}
        assert score(rows,['invalid']*len(rows))['missed_or_invalid'] == 3*per_class
        assert score(rows,[r['messages'][2]['content'] for r in rows])['risk_correct'] == len(rows)
