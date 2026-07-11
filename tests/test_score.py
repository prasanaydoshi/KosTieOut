"""Scorer unit tests: matching semantics and metric math on hand-built fixtures."""

from evals.schemas import (
    AgentRun,
    ErrorType,
    Finding,
    GroundTruth,
    PayApp,
    PayAppLine,
    SeededError,
)
from evals.score import score_run


def _payapp(payapp_id: str) -> PayApp:
    line = PayAppLine(
        line_no="001", description="Concrete", scheduled_value=100.0,
        previous_billed=10.0, this_period=10.0, total_completed=20.0,
        percent_complete=20.0, balance_to_finish=80.0, retainage=2.0,
    )
    return PayApp(
        payapp_id=payapp_id, contract_id="C-1", application_no=1,
        period_ending="2026-01-31", lines=[line],
        total_this_period=10.0, total_retainage=2.0, current_payment_due=9.0,
    )


def _err(etype: ErrorType, line_no: str = "001", impact: float = 100.0) -> SeededError:
    return SeededError(error_type=etype, line_no=line_no,
                       dollar_impact=impact, explanation="seeded")


def _finding(pid: str, etype: ErrorType, line_no: str = "001") -> Finding:
    return Finding(payapp_id=pid, line_no=line_no, error_type=etype)


def test_exact_match_is_tp():
    payapps = [_payapp("PA-1")]
    truths = [GroundTruth(payapp_id="PA-1", errors=[_err(ErrorType.OVERBILLING)])]
    run = AgentRun(agent_name="t", findings=[_finding("PA-1", ErrorType.OVERBILLING)])
    r = score_run(run, truths, payapps, dataset_seed=0)
    assert r.overall.tp == 1 and r.overall.fp == 0 and r.overall.fn == 0
    assert r.overall.precision == 1.0 and r.overall.recall == 1.0


def test_wrong_error_type_is_fp_plus_fn():
    payapps = [_payapp("PA-1")]
    truths = [GroundTruth(payapp_id="PA-1", errors=[_err(ErrorType.OVERBILLING)])]
    run = AgentRun(agent_name="t", findings=[_finding("PA-1", ErrorType.MATH_ERROR)])
    r = score_run(run, truths, payapps, dataset_seed=0)
    assert r.overall.tp == 0 and r.overall.fp == 1 and r.overall.fn == 1


def test_missed_error_is_fn():
    payapps = [_payapp("PA-1")]
    truths = [GroundTruth(payapp_id="PA-1", errors=[_err(ErrorType.RETAINAGE_ERROR)])]
    run = AgentRun(agent_name="t", findings=[])
    r = score_run(run, truths, payapps, dataset_seed=0)
    assert r.overall.fn == 1 and r.overall.recall == 0.0
    assert r.dollar_recall == 0.0


def test_duplicate_findings_are_deduped():
    payapps = [_payapp("PA-1")]
    truths = [GroundTruth(payapp_id="PA-1", errors=[_err(ErrorType.OVERBILLING)])]
    run = AgentRun(agent_name="t", findings=[
        _finding("PA-1", ErrorType.OVERBILLING),
        _finding("PA-1", ErrorType.OVERBILLING),
    ])
    r = score_run(run, truths, payapps, dataset_seed=0)
    assert r.overall.tp == 1 and r.overall.fp == 0


def test_clean_invoice_with_no_findings_is_perfect():
    payapps = [_payapp("PA-1")]
    truths = [GroundTruth(payapp_id="PA-1", errors=[])]
    run = AgentRun(agent_name="t", findings=[])
    r = score_run(run, truths, payapps, dataset_seed=0)
    assert r.overall.fp == 0 and r.overall.fn == 0
    assert r.dollar_recall == 1.0  # nothing at risk


def test_dollar_recall_weights_by_impact():
    payapps = [_payapp("PA-1")]
    truths = [GroundTruth(payapp_id="PA-1", errors=[
        _err(ErrorType.OVERBILLING, line_no="001", impact=900.0),
        _err(ErrorType.RETAINAGE_ERROR, line_no="001", impact=100.0),
    ])]
    # Agent catches only the big one.
    run = AgentRun(agent_name="t", findings=[_finding("PA-1", ErrorType.OVERBILLING)])
    r = score_run(run, truths, payapps, dataset_seed=0)
    assert r.overall.recall == 0.5
    assert r.dollar_recall == 0.9  # count-recall 50%, but 90% of dollars caught


def test_per_class_metrics_are_isolated():
    payapps = [_payapp("PA-1")]
    truths = [GroundTruth(payapp_id="PA-1", errors=[_err(ErrorType.OVERBILLING)])]
    run = AgentRun(agent_name="t", findings=[
        _finding("PA-1", ErrorType.OVERBILLING),
        _finding("PA-1", ErrorType.MISSING_BACKUP),  # false positive
    ])
    r = score_run(run, truths, payapps, dataset_seed=0)
    by = {c.error_type: c for c in r.by_class}
    assert by["overbilling"].tp == 1 and by["overbilling"].fp == 0
    assert by["missing_backup"].fp == 1 and by["missing_backup"].tp == 0
