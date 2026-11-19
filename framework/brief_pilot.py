"""Offline Snapshot evaluation: real records, clearly labelled diagnostic controls.

python -m framework.brief_pilot --controls --out runs/brief_pilot
python -m framework.brief_pilot --predictions predictions.json --out runs/predictions
Predictions: {record_id: Text2MBL_code}; absent selected IDs are scored as empty.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path
from .brief_eval import score_record
from .dsl import parse_program, print_program
from .sim import simulate


def select(records, groups=3):
    chosen=[]; seen=set()
    for r in sorted(records,key=lambda r:r['id']):
        if r['extras']['description_variant']!='d1' or r['source']['mic'] in seen: continue
        p,_=parse_program(r['code'])
        if not any('CreateDoorFor' in (s.sig or '') for s in p.stmts): continue
        pair=next((x for x in records if x['id']==r['id'][:-2]+'d2'),None)
        if pair is None or pair['code']!=r['code']: raise ValueError('missing/mismatched pair')
        chosen.extend([r,pair]); seen.add(r['source']['mic'])
        if len(seen)==groups: break
    if len(seen)!=groups: raise ValueError('not enough MIC groups')
    return chosen


def controls(record):
    p,issues=parse_program(record['code'])
    if issues: raise ValueError('invalid reference')
    yield 'gold_replay',record['code']
    snap=simulate(p)
    for s in p.stmts:
        if 'CreateDoorFor' not in (s.sig or ''): continue
        o=next(o for o in snap.openings if o.sid==s.sid)
        h=next(x for x in [*snap.modules,*snap.rooms] if x.var==o.host)
        _,lo,hi=h.rect.side(o.side)
        sign=1 if s.args['alignment'] in ('west','south') else -1
        for delta in (150,-150):
            if s.args['offset']+delta>=0 and o.start+delta*sign>=lo and o.end+delta*sign<=hi:
                q=copy.deepcopy(p); q.by_sid(s.sid).args['offset']+=delta
                yield 'door_shift_150mm',print_program(q)
                break
        else: continue
        break
    else: raise ValueError('no geometrically feasible door-shift control')
    q=copy.deepcopy(p); q.stmts[0].args['length']+=1000
    yield 'module_size_plus_1000mm',print_program(q)
    q=copy.deepcopy(p); room=next(s for s in q.stmts if (s.sig or '').startswith('Room.'))
    q.stmts.remove(room)
    yield 'missing_room',print_program(q)
    yield 'empty',''


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--dataset',type=Path,default=Path('datasets/mic/extracted/unseen.json'))
    ap.add_argument('--out',type=Path,default=Path('runs/brief_pilot'))
    mode=ap.add_mutually_exclusive_group(required=True); mode.add_argument('--controls',action='store_true'); mode.add_argument('--predictions',type=Path)
    args=ap.parse_args(); records=json.loads(args.dataset.read_text(encoding='utf-8')); chosen=select(records)
    predictions=json.loads(args.predictions.read_text(encoding='utf-8')) if args.predictions else None
    if predictions is not None and (not isinstance(predictions,dict) or set(predictions)-{r['id'] for r in chosen} or any(not isinstance(v,str) for v in predictions.values())):
        raise ValueError('predictions must map selected record IDs to code strings; unknown IDs rejected')
    rows=[]; detailed=[]
    for r in chosen:
        variants=controls(r) if args.controls else [('prediction',predictions.get(r['id'],''))]
        for name,code in variants:
            result=score_record(r,code)
            detailed.append({'condition':name,'predicted_code':code,**result})
            rows.append({'id':r['id'],'mic':r['source']['mic'],'variant':result['variant'],'condition':name,
                         'explicit_success':result['explicit']['success'],'explicit_passed':result['explicit']['passed'],'explicit_total':result['explicit']['constraints'],
                         'full_gold_success':result['full_gold']['success'],'gold_passed':result['full_gold']['passed'],'gold_total':result['full_gold']['constraints'],
                         'wf_failures':len(result['explicit']['wellformed_failures']),
                         'missing_prediction':predictions is not None and r['id'] not in predictions})
    args.out.mkdir(parents=True,exist_ok=True)
    (args.out/'details.json').write_text(json.dumps(detailed,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    summary={'mode':'diagnostic_controls_not_agent_results' if args.controls else 'provided_predictions',
             'dataset_sha256':hashlib.sha256(args.dataset.read_bytes()).hexdigest(),
             'evaluator_sha256':hashlib.sha256(Path(__file__).with_name('brief_eval.py').read_bytes()).hexdigest(),
             'selection':'lexicographically first eligible paired layout per first 3 MIC groups; before scoring',
             'rows':rows,'furniture_and_revit':'not_evaluated'}
    (args.out/'summary.json').write_text(json.dumps(summary,indent=2)+'\n',encoding='utf-8')
    for row in rows: print(row['id'],row['condition'],row['explicit_success'],row['full_gold_success'],str(row['explicit_passed'])+'/'+str(row['explicit_total']))


if __name__=='__main__': main()
