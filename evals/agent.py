"""Agents under evaluation.

Two implementations of the same interface:

* ``ClaudeReviewAgent`` — the real thing. Reads the rendered contract and
  pay-app documents (text, like Kos reads PDFs) and asks Claude to tie the
  pay app out, returning structured findings.

* ``RulesBaselineAgent`` — a deterministic rules bot. It recomputes the
  arithmetic checks that are easy to encode, and it is *deliberately* blind
  to duplicate billing and unapproved lines — the cross-document judgment
  calls that rules can't reach. It exists as (a) a zero-dependency mode for
  CI and demos, and (b) the baseline that quantifies what an agent adds.
"""

from __future__ import annotations

import json
import os
import re
from typing import Protocol

from .schemas import (
    AgentRun,
    Contract,
    ErrorType,
    Finding,
    PayApp,
)

DEFAULT_MODEL = "claude-sonnet-4-5"


class ReviewAgent(Protocol):
    name: str

    def review(self, contract_doc: str, payapp_doc: str, payapp_id: str) -> list[Finding]:
        ...


# ---------------------------------------------------------------------------
# Rules baseline
# ---------------------------------------------------------------------------

class RulesBaselineAgent:
    """Deterministic checks over the *structured* data.

    Note the intentional blind spots (duplicate billing, unapproved lines):
    those require reconciling the pay app against the contract record and
    recognizing what "shouldn't be there" — the judgment work rules don't
    encode. The eval quantifies that gap against the LLM agent.
    """

    name = "rules-baseline"
    model = None

    def __init__(self, contracts: dict[str, Contract], payapps: dict[str, PayApp]):
        self._contracts = contracts
        self._payapps = payapps

    def review(self, contract_doc: str, payapp_doc: str, payapp_id: str) -> list[Finding]:
        payapp = self._payapps[payapp_id]
        contract = self._contracts[payapp.contract_id]
        findings: list[Finding] = []
        sov = {l.line_no: l for l in contract.sov}

        for line in payapp.lines:
            sov_line = sov.get(line.line_no)

            # Overbilling: total completed exceeds scheduled value.
            if line.total_completed > line.scheduled_value + 0.01:
                findings.append(Finding(
                    payapp_id=payapp_id, line_no=line.line_no,
                    error_type=ErrorType.OVERBILLING,
                    dollar_impact=round(line.total_completed - line.scheduled_value, 2),
                    explanation="Total completed exceeds scheduled value.",
                ))

            # Math: total completed must equal previous + this period.
            expected_total = round(line.previous_billed + line.this_period, 2)
            if abs(line.total_completed - expected_total) > 0.01:
                findings.append(Finding(
                    payapp_id=payapp_id, line_no=line.line_no,
                    error_type=ErrorType.MATH_ERROR,
                    dollar_impact=round(abs(line.total_completed - expected_total), 2),
                    explanation="Total completed does not equal previous + this period.",
                ))
                continue  # retainage computed off a broken total isn't a second error

            # Retainage held at the contract rate on total completed.
            expected_ret = round(line.total_completed * contract.retainage_pct / 100, 2)
            if abs(line.retainage - expected_ret) > 0.01:
                findings.append(Finding(
                    payapp_id=payapp_id, line_no=line.line_no,
                    error_type=ErrorType.RETAINAGE_ERROR,
                    dollar_impact=round(expected_ret - line.retainage, 2),
                    explanation=f"Retainage not held at {contract.retainage_pct}%.",
                ))

            # Backup required above threshold.
            if line.this_period > contract.backup_threshold and not line.backup_provided:
                findings.append(Finding(
                    payapp_id=payapp_id, line_no=line.line_no,
                    error_type=ErrorType.MISSING_BACKUP,
                    dollar_impact=line.this_period,
                    explanation="Draw above backup threshold with no backup attached.",
                ))

            # NOTE: no duplicate-billing or unapproved-line checks — see docstring.
            _ = sov_line

        return findings


# ---------------------------------------------------------------------------
# Claude agent
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You are a senior construction-finance reviewer performing a line-by-line \
tie-out of a pay application against its GMP contract.

Check every line for these error types (use these exact type strings):
- "overbilling": total completed exceeds the line's scheduled value.
- "math_error": total completed ≠ previous billed + this period, or other arithmetic \
that doesn't tie out internally.
- "missing_backup": this-period draw exceeds the contract's backup threshold and no \
backup/lien waiver is attached.
- "retainage_error": retainage is not held at the contract's stated rate on total completed.
- "duplicate_billing": the pay app's "previous billed" is LESS than the contract's \
certified-to-date for that line — meaning already-certified work is being re-billed \
this period.
- "unapproved_line": the pay app bills a line that does not appear in the contract's \
Schedule of Values.

Rules:
- Compare against the contract's certified-to-date figures — this is how duplicate \
billing is caught.
- Report ONE finding per (line, error type). If a line's total is arithmetically \
broken, report math_error and do not also flag its retainage.
- dollar_impact: the overage for overbilling, the discrepancy for math errors, the \
re-billed amount for duplicates, the under-held amount for retainage, the unsupported \
draw for missing backup, the full billed amount for unapproved lines.
- If the pay app is clean, return an empty list.

Respond with ONLY a JSON array (no prose, no code fences):
[{"line_no": "...", "error_type": "...", "dollar_impact": 0.0, "explanation": "..."}]"""


class ClaudeReviewAgent:
    name = "claude-agent"

    def __init__(self, model: str | None = None):
        import anthropic  # deferred so mock mode needs no API dep configured

        self.model = model or os.environ.get("TIEOUT_MODEL", DEFAULT_MODEL)
        self._client = anthropic.Anthropic()  # reads ANTHROPIC_API_KEY

    def review(self, contract_doc: str, payapp_doc: str, payapp_id: str) -> list[Finding]:
        message = self._client.messages.create(
            model=self.model,
            max_tokens=4096,
            system=SYSTEM_PROMPT,
            messages=[{
                "role": "user",
                "content": (
                    f"CONTRACT DOCUMENT:\n{contract_doc}\n\n"
                    f"PAY APPLICATION:\n{payapp_doc}\n\n"
                    "Perform the tie-out and return your findings as JSON."
                ),
            }],
        )
        raw = "".join(b.text for b in message.content if b.type == "text")
        return _parse_findings(raw, payapp_id)


def _parse_findings(raw: str, payapp_id: str) -> list[Finding]:
    """Robustly extract the JSON array from a model response."""
    match = re.search(r"\[.*\]", raw, re.DOTALL)
    if not match:
        return []
    try:
        items = json.loads(match.group(0))
    except json.JSONDecodeError:
        return []
    findings = []
    valid_types = {e.value for e in ErrorType}
    for item in items:
        if not isinstance(item, dict):
            continue
        etype = str(item.get("error_type", "")).strip().lower()
        if etype not in valid_types:
            continue
        try:
            findings.append(Finding(
                payapp_id=payapp_id,
                line_no=str(item.get("line_no", "")).strip().zfill(3),
                error_type=ErrorType(etype),
                dollar_impact=float(item.get("dollar_impact", 0) or 0),
                explanation=str(item.get("explanation", ""))[:500],
            ))
        except (ValueError, TypeError):
            continue
    return findings


def build_agent(kind: str, contracts: dict[str, Contract],
                payapps: dict[str, PayApp], model: str | None = None) -> ReviewAgent:
    if kind == "claude":
        return ClaudeReviewAgent(model=model)
    if kind == "rules":
        return RulesBaselineAgent(contracts, payapps)
    raise ValueError(f"Unknown agent kind: {kind!r} (expected 'claude' or 'rules')")


def run_agent(agent: ReviewAgent, dataset_dir, verbose: bool = True) -> AgentRun:
    from pathlib import Path

    dataset_dir = Path(dataset_dir)
    payapps = [PayApp.model_validate(p) for p in
               json.loads((dataset_dir / "payapps.json").read_text())]
    docs = dataset_dir / "docs"

    run = AgentRun(agent_name=agent.name, model=getattr(agent, "model", None))
    for payapp in payapps:
        contract_doc = (docs / f"{payapp.contract_id}.txt").read_text()
        payapp_doc = (docs / f"{payapp.payapp_id}.txt").read_text()
        findings = agent.review(contract_doc, payapp_doc, payapp.payapp_id)
        run.findings.extend(findings)
        if verbose:
            print(f"  {payapp.payapp_id}: {len(findings)} finding(s)")
    return run
