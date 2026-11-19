"""Brief-aware evaluation for the controlled d1/d2 MiC dataset.

Consumes the existing record and Candidate/Snapshot interfaces, in mm.
Reference code is evaluator-only: never supplied to a generating agent here.
"""
from dataclasses import asdict
import math

from .constraints import Constraint, derive
from .constraints.core import Check, constraint, missing, TOL
from .core import evaluate
from .dsl import parse_program
from .sim import simulate


@constraint(entities=('room', 'host'))
def brief_room_host(w, room: str, host: str) -> Check:
    """Named room exists under the stated module/unit; wellformedness checks geometry."""
    r, h = w.room(room), w.host(host)
    if r is None or h is None:
        return missing('room/host', room if r is None else host)
    ok = h.var in (r.module, r.unit)
    return Check(ok, '' if ok else f'{room} is not in stated host {host}')


@constraint(entities=('host',))
def brief_opening(w, host: str, side: str, kind: str) -> Check:
    """An opening exists on the stated host wall; position and width unspecified."""
    h = w.any(host)
    if h is None:
        return missing('host', host)
    ok = any(o.host == h.var and o.side == side and o.kind == kind for o in w.snap.openings)
    return Check(ok, '' if ok else f'no {kind} hosted on {host}.{side}')


@constraint(entities=('room',))
def brief_room_open(w, room: str, open: bool) -> Check:
    r = w.room(room)
    if r is None: return missing('room', room)
    return Check(r.open == open, '' if r.open == open else f'{room}: openness differs')


@constraint(entities=('module',))
def brief_module_origin(w, module: str, x: float, y: float) -> Check:
    m = w.module(module)
    if m is None: return missing('module', module)
    residual = max(abs(m.rect.x-x), abs(m.rect.y-y))
    return Check(residual <= TOL, '' if residual <= TOL else 'module origin differs', residual)


def requirement_sets(record):
    """Fail closed on metadata drift or free-text/paraphrased briefs.

    Omission records identify coarse gold constraints, not everything omitted:
    downgrade them to the room host / opening wall clauses retained in d2.
    """
    from pipeline.text2mbl import _describe
    program, issues = parse_program(record['code'])
    if issues: raise ValueError('reference does not parse')
    snap = simulate(program)
    if not snap.ok: raise ValueError('reference does not execute')
    variant = record['extras']['description_variant']
    descriptions, expected_omitted = _describe(program)
    if variant not in ('d1', 'd2') or record['description'] != descriptions[variant]:
        raise ValueError('unsupported brief: requires reviewed controlled-description metadata')
    expected = expected_omitted if variant == 'd2' else []
    if record['extras'].get('omitted') != expected:
        raise ValueError('omission metadata does not match reference/description')
    full = derive(program, snap)
    omitted = {c['cid'] for c in expected}
    explicit = []
    by_sid = {s.sid:s for s in program.stmts}
    names = {s.var:s.args.get('name') for s in program.stmts if s.var}
    for c in full:
        if c.cid not in omitted:
            explicit.append(c)
            continue
        s = by_sid[c.source.removeprefix('gold:')]
        if c.type.startswith('room_'):
            host_ref = s.args.get('module') or s.args.get('unit')
            explicit.append(Constraint('brief_room_host', {'room':c.args['room'], 'host':names[host_ref.name]}, c.cid, source='brief:retained_host'))
        elif c.type in ('door','hole'):
            explicit.append(Constraint('brief_opening', {'host':c.args.get('host',c.args.get('module')), 'side':c.args['side'], 'kind':c.type}, c.cid, source='brief:retained_wall'))
        elif c.type != 'module_size':
            raise ValueError('unsupported omission type: '+c.type)
    for s in program.stmts:
        if s.sig == 'Module.absolute':
            p=s.args['point']
            explicit.append(Constraint('brief_module_origin', {'module':s.args['name'],'x':p.x,'y':p.y}, 'brief:origin:'+s.sid, source='brief:absolute_origin'))
        if variant == 'd1' and s.sig.startswith('Room.') and 'open' in s.args:
            explicit.append(Constraint('brief_room_open', {'room':s.args['name'],'open':s.args['open']}, 'brief:open:'+s.sid, source='brief:boundary'))
    return full, explicit


def _result(code, constraints):
    candidate = evaluate(code, constraints)
    ids = {c.cid for c in constraints}
    failed = [r for r in candidate.report.results if not r.ok and r.cid in ids]
    wf = [r for r in candidate.report.hard_failed if r.cid not in ids]
    def clean(r):
        d=asdict(r)
        if not math.isfinite(d['residual']): d['residual']=None
        return d
    return {'constraints':len(ids),'passed':len(ids)-len(failed),
            'satisfaction':(len(ids)-len(failed))/len(ids) if ids else None,
            'parse_ok':not candidate.issues,'exec_ok':candidate.snapshot.ok,
            'success':bool(ids) and not candidate.issues and candidate.snapshot.ok and not failed and not wf,
            'failed':[clean(r) for r in failed], 'wellformed_failures':[clean(r) for r in wf]}


def score_record(record, predicted_code):
    full, explicit = requirement_sets(record)
    return {'id':record['id'],'variant':record['extras']['description_variant'],
            'explicit':_result(predicted_code,explicit),'full_gold':_result(predicted_code,full),
            'annotation_quality':record.get('source',{}).get('annotation_quality'),
            'scope':'nominal room-level Snapshot; furniture, clear areas and Revit not assessed'}
