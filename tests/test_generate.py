"""Generator tests: determinism + every seeded error is detectable from the docs."""

import json

from evals.generate import generate_dataset, render_contract, render_payapp
from evals.schemas import Contract, ErrorType, GroundTruth, PayApp


def _load(tmp_path):
    contracts = {c["contract_id"]: Contract.model_validate(c)
                 for c in json.loads((tmp_path / "contracts.json").read_text())}
    payapps = [PayApp.model_validate(p)
               for p in json.loads((tmp_path / "payapps.json").read_text())]
    truths = [GroundTruth.model_validate(t)
              for t in json.loads((tmp_path / "ground_truth.json").read_text())]
    return contracts, payapps, truths


def test_same_seed_same_dataset(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    generate_dataset(a, n_invoices=6, seed=7)
    generate_dataset(b, n_invoices=6, seed=7)
    assert (a / "payapps.json").read_text() == (b / "payapps.json").read_text()
    assert (a / "ground_truth.json").read_text() == (b / "ground_truth.json").read_text()


def test_different_seed_different_dataset(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    generate_dataset(a, n_invoices=6, seed=7)
    generate_dataset(b, n_invoices=6, seed=8)
    assert (a / "payapps.json").read_text() != (b / "payapps.json").read_text()


def test_seeded_errors_hold_in_structured_data(tmp_path):
    """Every ground-truth label must correspond to a real, checkable defect."""
    generate_dataset(tmp_path, n_invoices=15, seed=42)
    contracts, payapps, truths = _load(tmp_path)
    truth_by_id = {t.payapp_id: t for t in truths}

    for payapp in payapps:
        contract = contracts[payapp.contract_id]
        sov = {l.line_no: l for l in contract.sov}
        for err in truth_by_id[payapp.payapp_id].errors:
            line = next((l for l in payapp.lines if l.line_no == err.line_no), None)
            assert line is not None, f"{err} points at a missing line"

            if err.error_type is ErrorType.OVERBILLING:
                assert line.total_completed > line.scheduled_value
            elif err.error_type is ErrorType.MATH_ERROR:
                assert abs(line.total_completed
                           - (line.previous_billed + line.this_period)) > 0.01
            elif err.error_type is ErrorType.MISSING_BACKUP:
                assert not line.backup_provided
                assert line.this_period > contract.backup_threshold
            elif err.error_type is ErrorType.RETAINAGE_ERROR:
                expected = line.total_completed * contract.retainage_pct / 100
                assert abs(line.retainage - expected) > 0.01
            elif err.error_type is ErrorType.DUPLICATE_BILLING:
                assert line.line_no in sov
                assert line.previous_billed < sov[line.line_no].prior_certified - 0.01
            elif err.error_type is ErrorType.UNAPPROVED_LINE:
                assert line.line_no not in sov


def test_rendered_docs_contain_all_lines(tmp_path):
    generate_dataset(tmp_path, n_invoices=5, seed=3)
    contracts, payapps, _ = _load(tmp_path)
    for payapp in payapps:
        doc = render_payapp(payapp)
        for line in payapp.lines:
            assert line.line_no in doc
        cdoc = render_contract(contracts[payapp.contract_id])
        for sov_line in contracts[payapp.contract_id].sov:
            assert sov_line.line_no in cdoc


def test_dataset_has_clean_and_dirty_invoices(tmp_path):
    generate_dataset(tmp_path, n_invoices=20, seed=42)
    _, _, truths = _load(tmp_path)
    n_clean = sum(1 for t in truths if not t.errors)
    n_dirty = sum(1 for t in truths if t.errors)
    assert n_clean >= 1, "need clean invoices to measure false positives"
    assert n_dirty >= 10
