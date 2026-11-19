from dataclasses import dataclass
import json
import pytest

from framework.agents import Ledger, Planner, Reply
from framework.agents.prompts import repairer_user, rewriter_user
from framework.aligned_eval import compare_record, METHODS, prepare, summarize
from framework.budget import BoundedLLM, BudgetExceeded, Limits
from framework.constraints import Constraint
from framework.orchestrator import PRESETS, Team, solve

GOOD = 'Module a = new Module(name: "A", point: initial_point, length: 4000, width: 3000);'
BAD = GOOD.replace('4000', '5000')
CONS = [Constraint('module_size', {'module':'A','length':4000,'width':3000},'r1')]


@dataclass
class Client:
    name: str = 'test-double'
    max_tokens: int = 4096
    retries: int = 3
    fail: bool = False
    def __call__(self, system, user):
        assert self.retries == 0
        if self.fail:
            raise RuntimeError('private response body must not escape')
        return Reply(GOOD, self.name, 30, 40, .001)


def test_single_agent_receives_requirements_and_rewrites_wellformed_wrong_code():
    seen = []
    def rewrite(brief, candidate, constraints):
        seen.append(candidate.report.feedback())
        assert constraints == CONS
        return GOOD
    out = solve('A is 4000 by 3000', Team(lambda *_:BAD, lambda _:CONS, rewrite), PRESETS['single_agent'])
    assert len(seen) == 1 and 'r1' in seen[0]
    assert out.final.solved and out.sim_evals == 2


def test_shared_inputs_override_no_plan_and_coder_for_every_method():
    def forbidden(*_):
        raise AssertionError('must reuse shared inputs')
    for method in METHODS:
        out = solve('brief', Team(forbidden, forbidden), PRESETS[method], shared_constraints=CONS, initial_code=GOOD)
        assert out.constraints == CONS and out.sim_evals == 1
        assert out.final.solved


def test_simulator_cap_stops_before_an_unusable_llm_repair():
    def forbidden(*_):
        raise AssertionError('no execution budget left')
    out = solve('A 4000 3000', Team(forbidden, rewriter=forbidden, repairer=forbidden),
                PRESETS['ours'], shared_constraints=CONS, initial_code=BAD, max_sim_evals=1)
    assert out.sim_evals == 1 and out.stop_reason == 'simulator_budget'


def test_search_and_rewrite_executions_are_counted_in_same_budget():
    out = solve('A is 4000 by 3000', Team(None, repairer=lambda *_:''), PRESETS['ours'],
                shared_constraints=CONS, initial_code=BAD, max_sim_evals=15)
    assert 1 < out.sim_evals <= 15 and out.final.solved


def test_api_attempts_errors_and_token_admission():
    llm = BoundedLLM(Client(), Limits(calls=1))
    llm('s', 'u')
    assert llm.charged_tokens == 70
    with pytest.raises(BudgetExceeded, match='llm_call_budget'):
        llm('s', 'u')
    fail = BoundedLLM(Client(fail=True))
    with pytest.raises(BudgetExceeded, match='api_error:RuntimeError'):
        fail('s', 'u')
    assert len(fail.calls) == 1 and fail.charged_tokens == 4354
    assert 'private' not in json.dumps(fail.calls)
    tight = BoundedLLM(Client(), Limits(tokens=300))
    with pytest.raises(BudgetExceeded, match='llm_token_budget'):
        tight('s','u')
    assert not tight.calls


def test_budget_stop_keeps_last_accepted_candidate():
    def stop(*_):
        raise BudgetExceeded('llm_call_budget')
    out = solve('brief', Team(None, rewriter=stop), PRESETS['single_agent'],
                shared_constraints=CONS, initial_code=BAD)
    assert '5000' in out.final.code and out.stop_reason == 'llm_call_budget'


def test_rewriters_and_patchers_receive_same_requirements_and_feedback():
    full = rewriter_user('brief', BAD, 'failure r1', CONS)
    patch = repairer_user('brief', BAD, 'failure r1', CONS)
    for text in (full, patch):
        assert 'failure r1' in text and CONS[0].describe() in text


def test_invalid_planning_never_becomes_runtime_success():
    class Malformed:
        def __call__(self, *_):
            return Reply('[null, {"type":"module_size","args":[]}]', 'fake')
    planner = Planner(Malformed(), Ledger())
    assert planner('brief') == [] and len(planner.rejected) == 2
    with pytest.raises(ValueError, match='no usable hard requirements'):
        prepare('brief', Malformed(), Ledger())


def test_failed_shared_generation_keeps_all_four_arms_and_denominators(tmp_path):
    from pathlib import Path
    from framework.brief_pilot import select
    record = select(json.loads(Path('datasets/mic/extracted/unseen.json').read_text()))[0]
    rows = compare_record(record, Client(fail=True), Limits(), tmp_path, 0)
    assert {r['method'] for r in rows} == set(METHODS)
    assert all(r['status'] == 'shared_generation_error' and not r['score']['explicit']['success'] for r in rows)


def test_returned_usage_overrun_is_flagged():
    @dataclass
    class Overrun(Client):
        def __call__(self, *_):
            return Reply('', self.name, 999999, 40)
    llm = BoundedLLM(Overrun())
    with pytest.raises(BudgetExceeded, match='provider_budget_overrun'):
        llm('s','u')
    assert llm.calls[0]['status'] == 'provider_budget_overrun'


def test_shared_generation_is_charged_once_per_arm_without_cross_arm_mutation():
    shared = BoundedLLM(Client())
    shared('planner', 'brief')
    shared('coder', 'brief')
    a = BoundedLLM(Client(), calls=shared.calls)
    b = BoundedLLM(Client(), calls=shared.calls)
    a('rewrite', 'feedback')
    assert len(shared.calls) == len(b.calls) == 2 and len(a.calls) == 3
    assert a.charged_tokens == 210 and b.charged_tokens == 140


def test_summary_retains_failed_samples_and_deduplicates_shared_network_calls(tmp_path):
    from pathlib import Path
    from framework.brief_pilot import select
    records = select(json.loads(Path('datasets/mic/extracted/unseen.json').read_text(encoding='utf-8')))
    rows = [row for i,r in enumerate(records)
            for row in compare_record(r, Client(fail=True), Limits(), tmp_path, i)]
    result = summarize(rows, {'selected_ids':[r['id'] for r in records]})
    assert len(rows) == 24 and result['physical_api_usage']['attempts'] == 6
    assert all(g['n'] == 3 and g['completed'] == 0 and g['explicit_success'] == 0 for g in result['groups'])
