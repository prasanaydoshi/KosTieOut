# tieout-evals

**Eval infrastructure for invoice-review agents.** A reproducible harness that measures how well an agent ties out construction pay applications against GMP contracts — the core workflow of an AI finance employee.

Built as a bounded project in the spirit of Kos's eval-infrastructure track: if an agent is going to certify million-dollar pay apps, you need a regression suite that says *exactly* what it catches, what it misses, and how many dollars that represents.

## What it does

1. **Generates a golden dataset** — synthetic GMP contracts (datacenter-flavored schedules of values: switchgear, UPS, cooling plant…) and pay applications with *seeded* errors and ground-truth labels. Fully deterministic from a seed: a regression suite, not a demo fixture.
2. **Runs an agent over the rendered documents** — agents read the same text a human reviewer would (G702/G703-style continuation sheets), not the structured JSON. Two agents ship:
   - `claude` — Claude reviews each contract/pay-app pair and returns structured findings.
   - `rules` — a deterministic baseline with *intentional* blind spots (see below).
3. **Scores findings against ground truth** — per-class precision/recall/F1, plus **dollar recall**: the share of seeded dollar impact caught. Catching the $400k overbill matters more than the $900 retainage rounding.
4. **Renders a dashboard** — React/TypeScript ledger UI: headline metrics, per-class strengths and blind spots, and an invoice-by-invoice drill-down of every catch, miss, and false alarm.

## Error taxonomy

| Class | What's seeded | How it's caught |
|---|---|---|
| `overbilling` | Total completed exceeds scheduled value | Line-internal check |
| `math_error` | Total ≠ previous + this period | Line-internal check |
| `missing_backup` | Draw over threshold, no lien waiver | Line + contract terms |
| `retainage_error` | Retainage held at wrong rate | Line + contract terms |
| `duplicate_billing` | "Previous billed" understated vs certified-to-date — certified work re-billed | **Cross-document reconciliation** |
| `unapproved_line` | Billed line absent from the contract SOV | **Cross-document reconciliation** |

The last two are the interesting ones: the pay app ties out *internally* — only reconciling against the contract record exposes them.

## The baseline is blind on purpose

`rules-baseline` encodes the arithmetic checks and skips the cross-document judgment calls. On the default dataset (seed 7, 12 invoices, 23 seeded errors):

```
=== rules-baseline ===
Precision 100.0%   Recall 69.6%   F1 82.0%
Dollars at risk $5,793,367   caught $4,455,919   dollar recall 76.9%

  overbilling          100.0%  100.0%
  math_error           100.0%  100.0%
  missing_backup       100.0%  100.0%
  retainage_error      100.0%  100.0%
  duplicate_billing      0.0%    0.0%   ← re-billed certified work sails through
  unapproved_line        0.0%    0.0%   ← phantom change orders sail through
```

That ~$1.3M gap is the quantified case for an agent — and the harness is what proves (and keeps proving, on every model/prompt change) that the agent actually closes it without giving back precision.

## Quickstart

```bash
pip install -e ".[dev]"

# Zero-config: generate dataset + run the rules baseline + score
python -m evals all --agent rules

# The real thing: run Claude over the documents
export ANTHROPIC_API_KEY=sk-ant-...
python -m evals all --agent claude          # default model claude-sonnet-4-5
python -m evals run --agent claude --model claude-haiku-4-5   # cheaper regression runs

# Dashboard
cd dashboard && npm install && npm run dev   # http://localhost:5173

# Tests (scorer semantics + generator invariants)
python -m pytest
```

`python -m evals run` re-runs an agent against the existing dataset — change the prompt, re-run, diff the scorecard.

## Architecture

```
                 seed
                  │
        ┌─────────▼─────────┐
        │ evals/generate.py │  synthetic contracts + pay apps
        └─────────┬─────────┘  + seeded errors + ground truth
                  │
     ┌────────────┼──────────────────┐
     │            │                  │
 docs/*.txt   ground_truth.json   payapps.json / contracts.json
 (agent input)    │                  │ (rules baseline + scorer)
     │            │                  │
┌────▼─────────┐  │   ┌──────────────▼──┐
│ evals/agent  │  │   │                 │
│ claude|rules │──┼──▶│  evals/score    │  match on (payapp, line, type)
└──────────────┘  └──▶│                 │  P/R/F1 per class + dollar recall
                      └────────┬────────┘
                               │ results.json
                      ┌────────▼────────┐
                      │   dashboard/    │  React + TS ledger UI
                      └─────────────────┘
```

## Design decisions

- **Agents read documents, not JSON.** The eval measures document review — parsing amounts out of a continuation sheet and reconciling across two documents — because that's the actual job.
- **Matching is strict**: a finding must agree on invoice, line, *and* error type. Flagging the right line for the wrong reason is a miss plus a false alarm, because a reviewer who writes the wrong reason on an audit memo hasn't done the tie-out.
- **One finding per (line, type)**; duplicates are deduped, not double-counted.
- **Clean invoices are in the set** (~25%) so false-positive behavior is measured, not assumed. An agent that flags everything is worse than useless in a finance workflow — it burns reviewer trust.
- **Dollar recall alongside count recall.** Error counts weight a rounding slip the same as a six-figure overbill; the metric a CFO cares about is dollars.
- **Deterministic generation** (`--seed`) so runs are comparable across prompts and models, and CI can pin a seed.

## Repo layout

```
evals/
  schemas.py     # pydantic models: contract, pay app, findings, results
  generate.py    # golden dataset generator + document renderer
  agent.py       # ClaudeReviewAgent, RulesBaselineAgent, robust output parsing
  score.py       # matcher + metrics
  cli.py         # generate | run | all
dataset/         # generated golden set (docs/ holds what agents read)
results/         # findings + scored results
dashboard/       # Vite + React + TS results UI
tests/           # scorer semantics + generator invariants (12 tests)
```

## What I'd build next

- **Trend tracking**: store every run keyed by (model, prompt hash, seed); chart recall over time so a prompt regression shows up as a red diff in CI.
- **Harder seeds**: multi-error lines, compounding errors (math error masking an overbill), stored-materials edge cases, change-order ledgers.
- **PDF rendering**: render pay apps to actual G702/G703 PDFs and eval the vision pipeline end-to-end.
- **Cost/latency columns**: dollars caught per dollar of inference.
