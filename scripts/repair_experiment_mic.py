#!/usr/bin/env python3
"""Offline repair experiment on the 39 Hong Kong MiC layouts (78 briefs x 3 seeds). No language model.
Same strategies, errors and judge as scripts/repair_experiment.py. Intervals resample whole layouts.
Needs numpy. Writes results/repair_mic.json."""
import json, re, sys
from pathlib import Path
import numpy as np
R=Path(__file__).resolve().parents[1]; sys.path[:0]=[str(R)]
from framework.agents import OracleCoder
from framework.constraints import apply_omissions, derive
from framework.dsl import parse_program
from framework.eval import judge, omitted_of
from framework.orchestrator import PRESETS, Team, solve
from framework.sim import simulate
recs=json.load(open(R/'datasets/mic/extracted/unseen.json')); lay=lambda i: re.sub(r'_d\d$','',i)
def cons(r): p,_=parse_program(r['code']); return apply_omissions(derive(p,simulate(p)),omitted_of(r))
C={r['id']:cons(r) for r in recs}; out=[]
for k in(1,2,3):
    for m,p in(('none','one_shot'),('ours','search_only'),('count','search_only-no_gate'),('all','search_only-no_scope')):
        for seed in(0,1,2):
            for r in recs:
                # one_shot plans nothing at run time; judge() always applies the reference requirements
                o=solve(r['description'],Team(coder=OracleCoder({r['description']:r['code']},k=k,seed=seed),planner=lambda b,c=C[r['id']]:c),PRESETS[p])
                j=judge(r,o); out.append(dict(k=k,m=m,seed=seed,id=r['id'],success=bool(j['success']),regressions=j['regressions'],sim_evals=o.sim_evals))
D=sorted({lay(r['id']) for r in recs}); W=np.random.default_rng(0).multinomial(len(D),[1/len(D)]*len(D),size=10000); T={}
print(len(recs),'briefs',len(D),'layouts')
for k in(1,2,3):
    v={}
    for m in('none','ours','count','all'):
        q=[r for r in out if r['k']==k and r['m']==m]; v[m]=np.array([np.mean([r['success'] for r in q if lay(r['id'])==d]) for d in D])*100
        T[f'{m}{k}']=dict(n=len(q),success=round(v[m].mean(),1),evals=round(float(np.mean([r['sim_evals'] for r in q])),1),regr=sum(r['regressions'] for r in q)); print(k,m,T[f'{m}{k}'])
    d=v['ours']-v['all']; ci=np.percentile(W@d/len(D),[2.5,97.5]); T[f'diff{k}']=[round(d.mean(),1),*ci.round(1)]; print('  ours-all',T[f'diff{k}'])
json.dump(T,open(R/'results'/'repair_mic.json','w'),indent=1,default=float)
