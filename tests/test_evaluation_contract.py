"""Evaluation-owned controls: synthetic briefs, no agent calls or prompt tuning."""
import copy
import json

import pytest

from framework.brief_eval import score_record
from framework.dsl import parse_program, print_program
from framework.evaluation import (EvaluationInputError, SUBMISSION_VERSION, evaluate_submission, load_json, main)
from pipeline.text2mbl import _describe

CODE = '''Module a = new Module(name: "Test Module", point: initial_point, length: 4000, width: 6000);
Unit u = new Unit(name: "Unit", modules: new List<Module> { a });
Room b = new Room(name: "Test Bath", module: a, unit: u, corner: "southeast", length: 1000, width: 2000, offset_direction: "none", offset: 0, open: false);
Room k = new Room(name: "Test Kitchen", module: a, unit: u, corner: "northeast", length: 1000, width: 1000, offset_direction: "none", offset: 0, open: true);
Room l = new Room(name: "Test Living", module: a, unit: u, regular: false);
Utils.CreateDoorForModule(module: a, direction: "south", alignment: "west", offset: 1000, set: "none", set_dimension: 0);
Utils.CreateDoorOnMidpointForRoom(room: b, direction: "north", set: "none", set_dimension: 0);'''


def make_pair(code=CODE, label='synthetic'):
    program, issues = parse_program(code)
    assert not issues
    descriptions, omitted = _describe(program)
    return [{'id':label+'_'+v, 'description':descriptions[v], 'code':code,
             'extras':{'description_variant':v, 'omitted':omitted if v=='d2' else []},
             'source':{'annotation_quality':'synthetic_test_only'}} for v in ('d1','d2')]


@pytest.fixture
def pair():
    return make_pair()


def submission(predictions):
    return {'schema_version':SUBMISSION_VERSION,'methods':predictions}


def mutate_code(line, key, value):
    program, _ = parse_program(CODE)
    program.stmts[line-1].args[key] = value
    return print_program(program)


def test_reference_and_renamed_unseen_entities_pass():
    for records in (make_pair(), make_pair(CODE.replace('Test', 'Other Layout'), 'new')):
        result = evaluate_submission(records, submission({'model':{r['id']:r['code'] for r in records}}))
        assert all(r['status']=='passed' for r in result['rows'])
        assert all(g['explicit_success_rate']==1 for g in result['groups'])
        assert result['mode']=='offline_provided_code'
        json.dumps(result, allow_nan=False)


@pytest.mark.parametrize('delta,expected', [(49.999,True),(50,True),(50.001,False),(-50,True),(-50.001,False)])
def test_door_tolerance_boundary_is_frozen(pair, delta, expected):
    code = mutate_code(6, 'offset', 1000+delta)
    detailed = score_record(pair[0], code)
    partial = score_record(pair[1], code)
    assert detailed['explicit']['success'] is expected
    assert partial['explicit']['success']  # d2 never demands the omitted door centre


@pytest.mark.parametrize('delta,expected', [(1,True),(1.001,False),(-1,True),(-1.001,False)])
def test_module_size_tolerance_boundary(pair, delta, expected):
    result = score_record(pair[0], mutate_code(1,'length',4000+delta))
    failed_size = any(x['type']=='module_size' for x in result['explicit']['failed'])
    assert failed_size is not expected


def test_d2_omitted_room_geometry_can_differ_but_wrong_host_cannot(pair):
    code = mutate_code(3,'width',1800)
    assert not score_record(pair[0],code)['explicit']['success']
    assert score_record(pair[1],code)['explicit']['success']
    assert not score_record(pair[1],code)['full_gold']['success']
    code = CODE.replace('Room b =', 'Module other = new Module("Other", new UV(5000, 0), 4000, 6000);\nRoom b =')
    code = code.replace('name: "Test Bath", module: a', 'name: "Test Bath", module: other')
    assert any(x['type']=='brief_room_host' for x in score_record(pair[1],code)['explicit']['failed'])


@pytest.mark.parametrize('line,key,value,kind', [(6,'direction','north','brief_opening'),
                                             (3,'name','Absent Bath','brief_room_host')])
def test_d2_still_requires_opening_wall_and_room_identity(pair,line,key,value,kind):
    result=score_record(pair[1],mutate_code(line,key,value))
    assert any(x['type']==kind for x in result['explicit']['failed'])


def test_full_requirement_score_does_not_override_overlap_failure(pair):
    extra='\nRoom extra = new Room(name: "Extra", module: a, unit: u, corner: "southeast", length: 1000, width: 2000, offset_direction: "none", offset: 0, open: false);'
    result=score_record(pair[1],CODE+extra)['explicit']
    assert result['satisfaction']==1 and not result['success']
    assert any(x['type']=='rooms_disjoint' for x in result['wellformed_failures'])


@pytest.mark.parametrize('overflow,expected', [(1,True),(1.001,False)])
def test_d2_door_position_is_free_but_wall_fit_is_required(pair,overflow,expected):
    # Right edge = offset + 580 + 810/2; host wall ends at 4000.
    result=score_record(pair[1],mutate_code(6,'offset',4000+overflow-580-405))['explicit']
    assert result['success'] is expected
    assert result['satisfaction']==1


@pytest.mark.parametrize('amount,expected', [(1000,True),(1000.001,False)])
def test_overlap_area_threshold_is_area_not_distance(pair,amount,expected):
    extra=(f'\nRoom extra = new Room(name: "Extra", module: a, unit: u, corner: "southeast", '
           f'length: 1, width: {amount}, offset_direction: "none", offset: 0, open: false);')
    result=score_record(pair[1],CODE+extra)['explicit']
    assert result['success'] is expected
    assert result['satisfaction']==1


@pytest.mark.parametrize('offset,expected', [(1,True),(1.001,False)])
def test_outside_area_threshold(pair,offset,expected):
    # Corner offsets pointing out of the host are ignored by the existing API.
    # Use the central-point overload so this control actually crosses the boundary.
    extra=(f'\nRoom extra = new Room(name: "Extra", unit: u, central_point: new UV({500-offset}, 500), '
           'length: 1000, width: 1000);')
    from framework.sim import simulate
    assert simulate(parse_program(CODE+extra)[0]).room('extra').rect.x == pytest.approx(-offset)
    result=score_record(pair[1],CODE+extra)['explicit']
    assert result['success'] is expected
    assert result['satisfaction']==1


def test_statuses_and_missing_outputs_stay_in_denominators(pair):
    methods={'missing':{},'empty':{r['id']:' ' for r in pair},
             'invalid_enum':{r['id']:mutate_code(6,'direction','diagonal') for r in pair},
             'exec_failure':{r['id']:CODE+'\nList<Module> parts = Utils.SplitModule(a, "west-east", 1.0);' for r in pair}}
    result=evaluate_submission(pair,submission(methods))
    expected={'missing':'missing_prediction','empty':'empty_prediction','invalid_enum':'parse_error','exec_failure':'execution_error'}
    assert all(r['status']==expected[r['method']] and not r['explicit']['success'] for r in result['rows'])
    assert all(g['expected']==1 and g['explicit_success_rate']==0 for g in result['groups'])
    assert all(g['submitted']==0 for g in result['groups'] if g['method']=='missing')
    json.dumps(result,allow_nan=False)  # infinite failure distances serialize as null


def test_macro_and_micro_and_fixed_denominators():
    records=make_pair()+make_pair('Module a = new Module("Small", initial_point, 4000, 6000);','small')
    result=evaluate_submission(records,submission({'m':{records[0]['id']:CODE, records[1]['id']:CODE}}))
    for group in result['groups']:
        assert group['expected']==2 and group['submitted']==1
        assert group['explicit_success_rate']==.5
        assert group['explicit_macro_satisfaction']==.5
        assert group['explicit_micro_satisfaction']==group['explicit_passed']/group['explicit_total']
        assert group['explicit_micro_satisfaction']>.5


@pytest.mark.parametrize('bad', [None,[],{'schema_version':'wrong','methods':{'m':{}}},
                                {'schema_version':SUBMISSION_VERSION,'methods':{}},
                                {'schema_version':SUBMISSION_VERSION,'methods':{'m':{}},'planner_constraints':[]}])
def test_bad_submission_contract_rejected(pair,bad):
    with pytest.raises(EvaluationInputError): evaluate_submission(pair,bad)


@pytest.mark.parametrize('value', [None,{},[],1,{'modules':[]}])
def test_noncode_prediction_rejected_not_silently_scored_empty(pair,value):
    with pytest.raises(EvaluationInputError,match='code strings'):
        evaluate_submission(pair,submission({'m':{pair[0]['id']:value}}))


def test_unknown_ids_and_duplicate_dataset_ids_rejected(pair):
    with pytest.raises(EvaluationInputError,match='unknown prediction IDs'):
        evaluate_submission(pair,submission({'m':{'typo_id':CODE}}))
    with pytest.raises(EvaluationInputError,match='duplicate record ID'):
        evaluate_submission(pair+[pair[0]],submission({'m':{}}))


@pytest.mark.parametrize('change', ['paraphrase','omissions','invalid_reference','missing_metadata','overlapping_reference'])
def test_annotation_errors_are_not_model_failures(pair,change):
    records=copy.deepcopy(pair)
    if change=='paraphrase': records[0]['description']+=' Make it comfortable.'
    elif change=='omissions': records[1]['extras']['omitted']=[]
    elif change=='invalid_reference': records[0]['code']='not supported C#;'
    elif change=='missing_metadata': del records[0]['extras']
    else:
        bad=CODE.replace('corner: "northeast"','corner: "southeast"')
        records=make_pair(bad)
    with pytest.raises(EvaluationInputError): evaluate_submission(records,submission({'m':{}}))


@pytest.mark.parametrize('content', ['{"a":1,"a":2}','{"a":NaN}','{"a":Infinity}','{"a":1e999}','{invalid}'])
def test_strict_json_loader_rejects_ambiguous_input(tmp_path,content):
    path=tmp_path/'bad.json'; path.write_text(content,encoding='utf-8')
    with pytest.raises(EvaluationInputError): load_json(path)


def test_cli_offline_roundtrip_and_no_overwrite(tmp_path,pair,monkeypatch,capsys):
    dataset,predictions,out=[tmp_path/x for x in ('records.json','predictions.json','report.json')]
    dataset.write_text(json.dumps(pair),encoding='utf-8')
    predictions.write_text(json.dumps(submission({'m':{r['id']:r['code'] for r in pair}})),encoding='utf-8')
    monkeypatch.setattr('sys.argv',['evaluation','--dataset',str(dataset),'--predictions',str(predictions),'--out',str(out)])
    main()
    assert all(r['status']=='passed' for r in load_json(out)['rows'])
    original=out.read_bytes()
    with pytest.raises(SystemExit): main()
    assert out.read_bytes()==original
