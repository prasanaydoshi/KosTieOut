"""Scoring: match agent findings against ground truth, compute metrics.

A finding matches a seeded error when (payapp_id, line_no, error_type) agree.
Unmatched findings are false positives; unmatched seeded errors are misses.

Beyond precision/recall we report **dollar recall** — the share of seeded
dollar impact the agent caught. In invoice review, catching the $400k
overbill matters more than the $900 retainage rounding; a metric that
weights errors equally would hide that.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from .schemas import (
    AgentRun,
    ClassMetrics,
    EvalResults,
    ErrorType,
    Finding,
    GroundTruth,
    InvoiceResult,
    MatchedFinding,
    PayApp,
)


def _prf(tp: int, fp: int, fn: int) -> tuple[float, float, float]:
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    return round(precision, 4), round(recall, 4), round(f1, 4)


def score_run(run: AgentRun, truths: list[GroundTruth],
              payapps: list[PayApp], dataset_seed: int) -> EvalResults:
    truth_by_id = {t.payapp_id: t for t in truths}
    payapp_by_id = {p.payapp_id: p for p in payapps}
    findings_by_id: dict[str, list[Finding]] = defaultdict(list)
    for f in run.findings:
        findings_by_id[f.payapp_id].append(f)

    class_counts: dict[str, dict[str, int]] = {
        e.value: {"tp": 0, "fp": 0, "fn": 0} for e in ErrorType
    }
    invoice_results: list[InvoiceResult] = []
    dollars_at_risk = 0.0
    dollars_caught = 0.0

    for payapp in payapps:
        truth = truth_by_id.get(payapp.payapp_id, GroundTruth(payapp_id=payapp.payapp_id, errors=[]))
        findings = findings_by_id.get(payapp.payapp_id, [])
        details: list[MatchedFinding] = []

        truth_keys = {(e.line_no, e.error_type): e for e in truth.errors}
        matched_truth: set[tuple[str, ErrorType]] = set()
        inv_caught = 0.0

        # Deduplicate agent findings on (line, type); repeats add no information.
        seen: set[tuple[str, ErrorType]] = set()
        for f in findings:
            key = (f.line_no, f.error_type)
            if key in seen:
                continue
            seen.add(key)
            if key in truth_keys:
                matched_truth.add(key)
                err = truth_keys[key]
                class_counts[f.error_type.value]["tp"] += 1
                inv_caught += err.dollar_impact
                details.append(MatchedFinding(
                    line_no=f.line_no, error_type=f.error_type, status="tp",
                    dollar_impact=err.dollar_impact,
                    agent_explanation=f.explanation,
                    truth_explanation=err.explanation,
                ))
            else:
                class_counts[f.error_type.value]["fp"] += 1
                details.append(MatchedFinding(
                    line_no=f.line_no, error_type=f.error_type, status="fp",
                    dollar_impact=f.dollar_impact,
                    agent_explanation=f.explanation,
                ))

        for key, err in truth_keys.items():
            if key not in matched_truth:
                class_counts[err.error_type.value]["fn"] += 1
                details.append(MatchedFinding(
                    line_no=err.line_no, error_type=err.error_type, status="fn",
                    dollar_impact=err.dollar_impact,
                    truth_explanation=err.explanation,
                ))

        inv_at_risk = round(sum(e.dollar_impact for e in truth.errors), 2)
        dollars_at_risk += inv_at_risk
        dollars_caught += inv_caught
        details.sort(key=lambda d: (d.line_no, d.status))
        invoice_results.append(InvoiceResult(
            payapp_id=payapp.payapp_id,
            application_no=payapp.application_no,
            period_ending=payapp.period_ending,
            total_this_period=payapp.total_this_period,
            n_seeded=len(truth.errors),
            n_caught=len(matched_truth),
            n_false_positives=sum(1 for d in details if d.status == "fp"),
            dollars_at_risk=inv_at_risk,
            dollars_caught=round(inv_caught, 2),
            details=details,
        ))

    by_class = []
    total = {"tp": 0, "fp": 0, "fn": 0}
    for etype, c in class_counts.items():
        p, r, f1 = _prf(c["tp"], c["fp"], c["fn"])
        by_class.append(ClassMetrics(
            error_type=etype, tp=c["tp"], fp=c["fp"], fn=c["fn"],
            precision=p, recall=r, f1=f1,
        ))
        for k in total:
            total[k] += c[k]

    p, r, f1 = _prf(total["tp"], total["fp"], total["fn"])
    overall = ClassMetrics(error_type="overall", tp=total["tp"], fp=total["fp"],
                           fn=total["fn"], precision=p, recall=r, f1=f1)

    return EvalResults(
        agent_name=run.agent_name,
        model=run.model,
        dataset_seed=dataset_seed,
        n_invoices=len(payapps),
        generated_at=datetime.now(timezone.utc).isoformat(timespec="seconds"),
        overall=overall,
        by_class=by_class,
        dollars_at_risk=round(dollars_at_risk, 2),
        dollars_caught=round(dollars_caught, 2),
        dollar_recall=round(dollars_caught / dollars_at_risk, 4) if dollars_at_risk else 1.0,
        invoices=invoice_results,
    )


def load_dataset(dataset_dir: Path) -> tuple[list[PayApp], list[GroundTruth], int]:
    payapps = [PayApp.model_validate(p) for p in
               json.loads((dataset_dir / "payapps.json").read_text())]
    truths = [GroundTruth.model_validate(t) for t in
              json.loads((dataset_dir / "ground_truth.json").read_text())]
    seed = json.loads((dataset_dir / "meta.json").read_text())["seed"]
    return payapps, truths, seed
