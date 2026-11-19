import copy
import json
from pathlib import Path
import pytest
from framework.brief_eval import score_record, requirement_sets
from framework.brief_pilot import select, controls
from framework.dsl import parse_program, print_program


@pytest.fixture
def records():
    return json.loads(Path('datasets/mic/extracted/unseen.json').read_text(encoding='utf-8'))


def test_all_current_records_replay(records):
    for r in records:
        result=score_record(r,r['code'])
        assert result['explicit']['success']
        assert result['full_gold']['success']


def test_paired_controls(records):
    chosen=select(records)
    assert len(chosen)==6 and len({r['source']['mic'] for r in chosen})==3
    for r in chosen:
        for name,code in controls(r):
            got=score_record(r,code)
            expected=name=='gold_replay' or (name=='door_shift_150mm' and r['id'].endswith('d2'))
            assert got['explicit']['success']==expected,(r['id'],name,got)
            assert got['full_gold']['success']==(name=='gold_replay')


def test_metadata_drift_rejected(records):
    r=copy.deepcopy(records[1]); r['extras']['omitted']=[]
    with pytest.raises(ValueError,match='omission'): requirement_sets(r)


def test_paraphrase_not_silently_scored(records):
    r=copy.deepcopy(records[1]); r['description']+=' Make it comfortable.'
    with pytest.raises(ValueError,match='unsupported brief'): requirement_sets(r)


def test_d2_retains_door_side(records):
    r=records[1]; p,_=parse_program(r['code'])
    door=next(s for s in p.stmts if 'CreateDoorForModule' in (s.sig or ''))
    door.args['direction']='north'
    got=score_record(r,print_program(p))
    assert any(x['type']=='brief_opening' for x in got['explicit']['failed'])


def test_d1_checks_boundary_openness(records):
    r=records[0]; p,_=parse_program(r['code'])
    room=next(s for s in p.stmts if (s.sig or '').startswith('Room.') and 'open' in s.args)
    room.args['open']=not room.args['open']
    got=score_record(r,print_program(p))
    assert any(x['type']=='brief_room_open' for x in got['explicit']['failed'])


def test_origin_not_lost(records):
    from framework.dsl.ast import UVLit
    r=records[1]; p,_=parse_program(r['code']); p.stmts[0].args['point']=UVLit(1000,0)
    got=score_record(r,print_program(p))
    assert any(x['type']=='brief_module_origin' for x in got['explicit']['failed'])
