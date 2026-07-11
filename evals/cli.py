"""CLI entry point.

    python -m evals generate [--n 12] [--seed 42]
    python -m evals run      [--agent rules|claude] [--model ...]
    python -m evals all      [--agent rules|claude] [--n 12] [--seed 42]

`all` = generate → run → score → write results for the dashboard.
"""

from __future__ import annotations

import argparse
import json
import shutil
from pathlib import Path

from .agent import build_agent, run_agent
from .generate import generate_dataset
from .schemas import AgentRun, Contract, PayApp
from .score import load_dataset, score_run

ROOT = Path(__file__).resolve().parent.parent
DATASET_DIR = ROOT / "dataset"
RESULTS_DIR = ROOT / "results"
DASHBOARD_PUBLIC = ROOT / "dashboard" / "public"


def _load_structured(dataset_dir: Path) -> tuple[dict[str, Contract], dict[str, PayApp]]:
    contracts = {c["contract_id"]: Contract.model_validate(c)
                 for c in json.loads((dataset_dir / "contracts.json").read_text())}
    payapps = {p["payapp_id"]: PayApp.model_validate(p)
               for p in json.loads((dataset_dir / "payapps.json").read_text())}
    return contracts, payapps


def _sync_docs() -> None:
    """Copy rendered documents into the dashboard so it can display them."""
    src = DATASET_DIR / "docs"
    if src.exists():
        dst = DASHBOARD_PUBLIC / "docs"
        if dst.exists():
            try:
                shutil.rmtree(dst)
            except OSError:
                pass  # restricted filesystems may block deletes; overwrite instead
        shutil.copytree(src, dst, dirs_exist_ok=True)


def cmd_generate(args) -> None:
    generate_dataset(DATASET_DIR, n_invoices=args.n, seed=args.seed)
    _sync_docs()


def cmd_run(args) -> None:
    contracts, payapps = _load_structured(DATASET_DIR)
    agent = build_agent(args.agent, contracts, payapps, model=args.model)
    print(f"Running agent '{agent.name}' over {len(payapps)} pay apps...")
    run = run_agent(agent, DATASET_DIR)

    RESULTS_DIR.mkdir(exist_ok=True)
    findings_path = RESULTS_DIR / f"findings_{agent.name}.json"
    findings_path.write_text(run.model_dump_json(indent=2))
    print(f"Findings → {findings_path}")

    _score_and_save(run)


def _score_and_save(run: AgentRun) -> None:
    payapps, truths, seed = load_dataset(DATASET_DIR)
    results = score_run(run, truths, payapps, dataset_seed=seed)

    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / "results.json"
    out.write_text(results.model_dump_json(indent=2))
    DASHBOARD_PUBLIC.mkdir(parents=True, exist_ok=True)
    (DASHBOARD_PUBLIC / "results.json").write_text(results.model_dump_json(indent=2))
    _sync_docs()

    o = results.overall
    print(f"\n=== {results.agent_name}"
          + (f" ({results.model})" if results.model else "") + " ===")
    print(f"Invoices: {results.n_invoices}   Seeded errors: {o.tp + o.fn}")
    print(f"Precision {o.precision:.1%}   Recall {o.recall:.1%}   F1 {o.f1:.1%}")
    print(f"Dollars at risk ${results.dollars_at_risk:,.0f}   "
          f"caught ${results.dollars_caught:,.0f}   "
          f"dollar recall {results.dollar_recall:.1%}")
    print("\nPer class (P / R / F1):")
    for c in results.by_class:
        print(f"  {c.error_type:<20} {c.precision:>6.1%} {c.recall:>7.1%} {c.f1:>7.1%}"
              f"   (tp={c.tp} fp={c.fp} fn={c.fn})")
    print(f"\nResults → {out}  (+ dashboard/public/results.json)")


def cmd_all(args) -> None:
    generate_dataset(DATASET_DIR, n_invoices=args.n, seed=args.seed)
    cmd_run(args)


def main() -> None:
    parser = argparse.ArgumentParser(prog="evals",
                                     description="Pay-app tie-out eval harness")
    sub = parser.add_subparsers(dest="command", required=True)

    p_gen = sub.add_parser("generate", help="Generate the golden dataset")
    p_gen.add_argument("--n", type=int, default=12)
    p_gen.add_argument("--seed", type=int, default=7)
    p_gen.set_defaults(func=cmd_generate)

    p_run = sub.add_parser("run", help="Run an agent + score it")
    p_run.add_argument("--agent", choices=["rules", "claude"], default="claude")
    p_run.add_argument("--model", default=None)
    p_run.set_defaults(func=cmd_run)

    p_all = sub.add_parser("all", help="generate + run + score")
    p_all.add_argument("--agent", choices=["rules", "claude"], default="claude")
    p_all.add_argument("--model", default=None)
    p_all.add_argument("--n", type=int, default=12)
    p_all.add_argument("--seed", type=int, default=7)
    p_all.set_defaults(func=cmd_all)

    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
