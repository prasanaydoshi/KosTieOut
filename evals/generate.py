"""Golden dataset generator.

Creates synthetic GMP contracts and pay applications with *seeded* errors and
a ground-truth label file. Everything is driven by a fixed RNG seed so the
dataset is fully reproducible — a regression suite, not a demo fixture.

Each pay app is also rendered to a human-readable text document (the thing an
agent actually reads), so the eval measures document review, not JSON diffing.
"""

from __future__ import annotations

import json
import random
import shutil
from pathlib import Path

from .schemas import (
    Contract,
    ErrorType,
    GroundTruth,
    PayApp,
    PayAppLine,
    SeededError,
    SOVLine,
)

# Datacenter-flavored trades: the world Kos's customers live in.
TRADES = [
    ("General Conditions", 1_200_000, 2_400_000),
    ("Sitework & Utilities", 2_000_000, 6_000_000),
    ("Concrete & Foundations", 3_000_000, 9_000_000),
    ("Structural Steel", 2_500_000, 8_000_000),
    ("Electrical — Switchgear", 4_000_000, 14_000_000),
    ("Generators & Fuel Systems", 3_000_000, 10_000_000),
    ("UPS & Battery Systems", 2_500_000, 8_000_000),
    ("Mechanical — Cooling Plant", 4_000_000, 12_000_000),
    ("Plumbing & Piping", 900_000, 2_500_000),
    ("Fire Protection", 700_000, 1_800_000),
    ("Security & Access Control", 500_000, 1_500_000),
    ("Commissioning", 600_000, 1_600_000),
]

CONTRACTORS = [
    "Meridian Build Group", "Ironline Constructors", "Cascade Heavy Civil",
    "Vector Power Systems", "Bluepeak Mechanical", "Stonebridge GC",
]

PROJECTS = [
    "Hyperscale Campus — Building 2", "Substation Expansion Phase III",
    "Gigafactory Fit-Out — Hall C", "Launch Complex Utilities Upgrade",
    "Cooling Plant Retrofit — DC-West", "Microgrid & Backup Power Program",
]

OWNER = "Northstar Infrastructure Partners"


def _money(rng: random.Random, lo: float, hi: float) -> float:
    return round(rng.uniform(lo, hi), 2)


def _make_contract(rng: random.Random, idx: int) -> Contract:
    n_lines = rng.randint(6, 9)
    trades = rng.sample(TRADES, n_lines)
    sov = []
    for i, (name, lo, hi) in enumerate(trades, start=1):
        value = _money(rng, lo, hi)
        # Project is mid-flight: 20–70% already certified.
        prior = round(value * rng.uniform(0.20, 0.70), 2)
        sov.append(SOVLine(
            line_no=f"{i:03d}",
            description=name,
            scheduled_value=value,
            prior_certified=prior,
        ))
    return Contract(
        contract_id=f"C-{2026}{idx:03d}",
        project_name=rng.choice(PROJECTS),
        contractor=rng.choice(CONTRACTORS),
        owner=OWNER,
        gmp_sum=round(sum(l.scheduled_value for l in sov), 2),
        retainage_pct=10.0,
        backup_threshold=50_000.0,
        sov=sov,
    )


def _clean_line(rng: random.Random, sov: SOVLine, retainage_pct: float) -> PayAppLine:
    """A correctly computed pay-app line billed against one SOV line."""
    headroom = sov.scheduled_value - sov.prior_certified
    this_period = round(headroom * rng.uniform(0.05, 0.45), 2)
    total = round(sov.prior_certified + this_period, 2)
    return PayAppLine(
        line_no=sov.line_no,
        description=sov.description,
        scheduled_value=sov.scheduled_value,
        previous_billed=sov.prior_certified,
        this_period=this_period,
        total_completed=total,
        percent_complete=round(100 * total / sov.scheduled_value, 1),
        balance_to_finish=round(sov.scheduled_value - total, 2),
        retainage=round(total * retainage_pct / 100, 2),
        backup_provided=True,
    )


# ---------------------------------------------------------------------------
# Error seeders — each mutates one line and returns the ground-truth record.
# ---------------------------------------------------------------------------

def _seed_overbilling(rng, line: PayAppLine, contract: Contract) -> SeededError:
    overage = round(line.scheduled_value * rng.uniform(0.05, 0.20), 2)
    line.this_period = round(line.scheduled_value - line.previous_billed + overage, 2)
    line.total_completed = round(line.previous_billed + line.this_period, 2)
    line.percent_complete = round(100 * line.total_completed / line.scheduled_value, 1)
    line.balance_to_finish = round(line.scheduled_value - line.total_completed, 2)
    line.retainage = round(line.total_completed * contract.retainage_pct / 100, 2)
    return SeededError(
        error_type=ErrorType.OVERBILLING, line_no=line.line_no, dollar_impact=overage,
        explanation=(
            f"Line {line.line_no} ({line.description}) bills total completed "
            f"${line.total_completed:,.2f} against a scheduled value of "
            f"${line.scheduled_value:,.2f} — ${overage:,.2f} over contract."
        ),
    )


def _seed_math_error(rng, line: PayAppLine, contract: Contract) -> SeededError:
    delta = round(line.this_period * rng.uniform(0.08, 0.30), 2)
    line.total_completed = round(line.previous_billed + line.this_period + delta, 2)
    # Downstream fields computed off the (wrong) total, as a sloppy biller would.
    line.percent_complete = round(100 * line.total_completed / line.scheduled_value, 1)
    line.balance_to_finish = round(line.scheduled_value - line.total_completed, 2)
    line.retainage = round(line.total_completed * contract.retainage_pct / 100, 2)
    return SeededError(
        error_type=ErrorType.MATH_ERROR, line_no=line.line_no, dollar_impact=delta,
        explanation=(
            f"Line {line.line_no}: total completed ${line.total_completed:,.2f} ≠ "
            f"previous ${line.previous_billed:,.2f} + this period "
            f"${line.this_period:,.2f} (off by ${delta:,.2f})."
        ),
    )


def _seed_missing_backup(rng, line: PayAppLine, contract: Contract) -> SeededError:
    # Ensure the draw is comfortably above the backup threshold, then drop docs.
    if line.this_period <= contract.backup_threshold:
        line.this_period = round(contract.backup_threshold * rng.uniform(1.5, 4.0), 2)
        line.total_completed = round(line.previous_billed + line.this_period, 2)
        line.percent_complete = round(100 * line.total_completed / line.scheduled_value, 1)
        line.balance_to_finish = round(line.scheduled_value - line.total_completed, 2)
        line.retainage = round(line.total_completed * contract.retainage_pct / 100, 2)
    line.backup_provided = False
    return SeededError(
        error_type=ErrorType.MISSING_BACKUP, line_no=line.line_no,
        dollar_impact=line.this_period,
        explanation=(
            f"Line {line.line_no} draws ${line.this_period:,.2f} this period "
            f"(above the ${contract.backup_threshold:,.0f} threshold) with no lien "
            f"waiver or vendor backup attached."
        ),
    )


def _seed_retainage_error(rng, line: PayAppLine, contract: Contract) -> SeededError:
    wrong_pct = rng.choice([5.0, 0.0, 2.5])
    correct = round(line.total_completed * contract.retainage_pct / 100, 2)
    line.retainage = round(line.total_completed * wrong_pct / 100, 2)
    impact = round(correct - line.retainage, 2)
    return SeededError(
        error_type=ErrorType.RETAINAGE_ERROR, line_no=line.line_no, dollar_impact=impact,
        explanation=(
            f"Line {line.line_no} holds retainage at {wrong_pct}% instead of the "
            f"contract's {contract.retainage_pct}% — ${impact:,.2f} under-held."
        ),
    )


def _seed_duplicate_billing(rng, line: PayAppLine, contract: Contract) -> SeededError:
    # Understate previous billed vs the certified record, re-billing certified work.
    dup = round(line.previous_billed * rng.uniform(0.10, 0.35), 2)
    line.previous_billed = round(line.previous_billed - dup, 2)
    line.this_period = round(line.this_period + dup, 2)
    # Totals still tie out internally — only the contract record exposes it.
    line.total_completed = round(line.previous_billed + line.this_period, 2)
    line.percent_complete = round(100 * line.total_completed / line.scheduled_value, 1)
    line.balance_to_finish = round(line.scheduled_value - line.total_completed, 2)
    line.retainage = round(line.total_completed * contract.retainage_pct / 100, 2)
    return SeededError(
        error_type=ErrorType.DUPLICATE_BILLING, line_no=line.line_no, dollar_impact=dup,
        explanation=(
            f"Line {line.line_no} reports previous billed ${line.previous_billed:,.2f} "
            f"but ${line.previous_billed + dup:,.2f} was already certified — "
            f"${dup:,.2f} of certified work re-billed this period."
        ),
    )


SEEDERS = {
    ErrorType.OVERBILLING: _seed_overbilling,
    ErrorType.MATH_ERROR: _seed_math_error,
    ErrorType.MISSING_BACKUP: _seed_missing_backup,
    ErrorType.RETAINAGE_ERROR: _seed_retainage_error,
    ErrorType.DUPLICATE_BILLING: _seed_duplicate_billing,
}


def _seed_unapproved_line(rng, payapp_lines: list[PayAppLine], contract: Contract) -> SeededError:
    """Adds a line that exists nowhere in the contract SOV."""
    used = {l.description for l in payapp_lines}
    extras = [t for t in TRADES if t[0] not in used] or [("Owner-Directed Extras", 100_000, 400_000)]
    name, lo, hi = rng.choice(extras)
    amount = _money(rng, lo * 0.05, hi * 0.10)
    line_no = f"{len(payapp_lines) + 1:03d}"
    payapp_lines.append(PayAppLine(
        line_no=line_no,
        description=f"{name} (CO pending)",
        scheduled_value=amount,
        previous_billed=0.0,
        this_period=amount,
        total_completed=amount,
        percent_complete=100.0,
        balance_to_finish=0.0,
        retainage=round(amount * contract.retainage_pct / 100, 2),
        backup_provided=True,
    ))
    return SeededError(
        error_type=ErrorType.UNAPPROVED_LINE, line_no=line_no, dollar_impact=amount,
        explanation=(
            f"Line {line_no} ({name}) bills ${amount:,.2f} but does not appear in "
            f"the contract Schedule of Values and no approved change order exists."
        ),
    )


def _make_payapp(rng: random.Random, contract: Contract, idx: int) -> tuple[PayApp, GroundTruth]:
    lines = [_clean_line(rng, sov, contract.retainage_pct) for sov in contract.sov]

    errors: list[SeededError] = []
    # ~25% of pay apps are clean; the rest carry 1–3 seeded errors.
    if rng.random() > 0.25:
        n_errors = rng.randint(1, 3)
        types = rng.sample(list(ErrorType), n_errors)
        mutable = [l for l in lines]
        rng.shuffle(mutable)
        for etype in types:
            if etype is ErrorType.UNAPPROVED_LINE:
                errors.append(_seed_unapproved_line(rng, lines, contract))
            else:
                if not mutable:
                    break
                line = mutable.pop()
                errors.append(SEEDERS[etype](rng, line, contract))

    payapp_id = f"PA-{contract.contract_id}-{idx:02d}"
    total_this_period = round(sum(l.this_period for l in lines), 2)
    total_retainage = round(sum(l.retainage for l in lines), 2)
    payapp = PayApp(
        payapp_id=payapp_id,
        contract_id=contract.contract_id,
        application_no=idx,
        period_ending=f"2026-{rng.randint(1, 6):02d}-28",
        lines=lines,
        total_this_period=total_this_period,
        total_retainage=total_retainage,
        current_payment_due=round(total_this_period - sum(
            l.retainage - round((l.previous_billed) * contract.retainage_pct / 100, 2)
            for l in lines
        ), 2),
    )
    return payapp, GroundTruth(payapp_id=payapp_id, errors=errors)


# ---------------------------------------------------------------------------
# Document rendering — what the agent actually reads.
# ---------------------------------------------------------------------------

def render_contract(c: Contract) -> str:
    rows = "\n".join(
        f"  {l.line_no}  {l.description:<32} scheduled ${l.scheduled_value:>13,.2f}   "
        f"certified to date ${l.prior_certified:>13,.2f}"
        for l in c.sov
    )
    return f"""GMP CONTRACT SUMMARY — {c.contract_id}
Project:    {c.project_name}
Owner:      {c.owner}
Contractor: {c.contractor}
GMP Sum:    ${c.gmp_sum:,.2f}
Retainage:  {c.retainage_pct}% held on all work completed
Backup:     draws over ${c.backup_threshold:,.0f} in a period require lien waiver + vendor backup

SCHEDULE OF VALUES (with certified-to-date through prior application):
{rows}
"""


def render_payapp(p: PayApp) -> str:
    rows = "\n".join(
        f"  {l.line_no}  {l.description:<32} sched ${l.scheduled_value:>12,.2f}  "
        f"prev ${l.previous_billed:>12,.2f}  this period ${l.this_period:>12,.2f}  "
        f"total ${l.total_completed:>12,.2f}  {l.percent_complete:>5.1f}%  "
        f"balance ${l.balance_to_finish:>12,.2f}  retainage ${l.retainage:>11,.2f}  "
        f"backup: {'attached' if l.backup_provided else 'NOT PROVIDED'}"
        for l in p.lines
    )
    return f"""APPLICATION AND CERTIFICATE FOR PAYMENT — {p.payapp_id}
Contract:        {p.contract_id}
Application No.: {p.application_no}
Period Ending:   {p.period_ending}

CONTINUATION SHEET:
{rows}

Total billed this period: ${p.total_this_period:,.2f}
Total retainage held:     ${p.total_retainage:,.2f}
Current payment due:      ${p.current_payment_due:,.2f}
"""


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def generate_dataset(out_dir: Path, n_invoices: int = 12, seed: int = 42) -> None:
    rng = random.Random(seed)
    out_dir.mkdir(parents=True, exist_ok=True)
    docs_dir = out_dir / "docs"
    if docs_dir.exists():
        try:
            shutil.rmtree(docs_dir)  # drop stale docs from previous seeds
        except OSError:
            pass  # restricted filesystems may block deletes; files are overwritten below
    docs_dir.mkdir(exist_ok=True)

    contracts, payapps, truths = [], [], []
    for i in range(n_invoices):
        contract = _make_contract(rng, i + 1)
        payapp, truth = _make_payapp(rng, contract, rng.randint(3, 14))
        contracts.append(contract)
        payapps.append(payapp)
        truths.append(truth)
        (docs_dir / f"{contract.contract_id}.txt").write_text(render_contract(contract))
        (docs_dir / f"{payapp.payapp_id}.txt").write_text(render_payapp(payapp))

    (out_dir / "contracts.json").write_text(json.dumps(
        [c.model_dump() for c in contracts], indent=2))
    (out_dir / "payapps.json").write_text(json.dumps(
        [p.model_dump() for p in payapps], indent=2))
    (out_dir / "ground_truth.json").write_text(json.dumps(
        [t.model_dump() for t in truths], indent=2))
    meta = {"seed": seed, "n_invoices": n_invoices,
            "n_seeded_errors": sum(len(t.errors) for t in truths)}
    (out_dir / "meta.json").write_text(json.dumps(meta, indent=2))
    print(f"Generated {n_invoices} contract/pay-app pairs "
          f"({meta['n_seeded_errors']} seeded errors) → {out_dir}")
