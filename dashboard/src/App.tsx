import { useEffect, useState } from "react";
import type { EvalResults, InvoiceResult, MatchedFinding } from "./types";

const pct = (x: number) => `${(x * 100).toFixed(1)}%`;
const usd = (x: number) =>
  x.toLocaleString("en-US", { style: "currency", currency: "USD", maximumFractionDigits: 0 });

const TYPE_LABELS: Record<string, string> = {
  overbilling: "Overbilling",
  math_error: "Math error",
  missing_backup: "Missing backup",
  retainage_error: "Retainage error",
  duplicate_billing: "Duplicate billing",
  unapproved_line: "Unapproved line",
};

const contractIdOf = (payappId: string) =>
  payappId.replace(/^PA-/, "").replace(/-\d+$/, "");

function MetricCard(props: {
  label: string; value: string; sub: string; plain: string; tone?: string;
}) {
  return (
    <div className={`card ${props.tone ?? ""}`}>
      <div className="label">{props.label}</div>
      <div className="value">{props.value}</div>
      <div className="sub">{props.sub}</div>
      <div className="plain">{props.plain}</div>
    </div>
  );
}

function ClassRows({ results }: { results: EvalResults }) {
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    const t = setTimeout(() => setArmed(true), 150);
    return () => clearTimeout(t);
  }, []);

  return (
    <div className="classgrid">
      <div className="head">Error class</div>
      <div className="head">Precision</div>
      <div className="head">Recall</div>
      <div className="head" style={{ textAlign: "right" }}>F1</div>
      {results.by_class.map((c) => (
        <FragmentRow key={c.error_type} c={c} seeded={c.tp + c.fn} armed={armed} />
      ))}
    </div>
  );
}

function FragmentRow({ c, seeded, armed }: {
  c: EvalResults["by_class"][number]; seeded: number; armed: boolean;
}) {
  const zero = seeded > 0 && c.recall === 0;
  return (
    <>
      <div className="cls-name">
        {TYPE_LABELS[c.error_type] ?? c.error_type}
        <span className="counts">
          {seeded} planted · {c.tp} caught · {c.fp} false alarm{c.fp === 1 ? "" : "s"}
        </span>
      </div>
      <div className="bar">
        <i style={{ width: armed ? pct(c.precision) : 0 }} className={zero ? "zero" : ""} />
      </div>
      <div className="bar recall">
        <i style={{ width: armed ? pct(c.recall) : 0 }} className={zero ? "zero" : ""} />
      </div>
      <div className={`cls-f1 ${zero ? "zero" : ""}`}>
        {seeded === 0 && c.fp === 0 ? "·" : pct(c.f1)}
      </div>
    </>
  );
}

function DocViewer({ invoices }: { invoices: InvoiceResult[] }) {
  const [payappId, setPayappId] = useState(invoices[0]?.payapp_id ?? "");
  const [tab, setTab] = useState<"payapp" | "contract">("payapp");
  const [text, setText] = useState("Loading document...");

  useEffect(() => {
    if (!payappId) return;
    const file = tab === "payapp" ? payappId : contractIdOf(payappId);
    fetch(`/docs/${file}.txt`)
      .then((r) => {
        if (!r.ok) throw new Error(`${r.status}`);
        return r.text();
      })
      .then(setText)
      .catch(() => setText(
        "Document not found. Run `python -m evals generate` to sync documents into the dashboard.",
      ));
  }, [payappId, tab]);

  if (!invoices.length) return null;

  return (
    <div className="docviewer">
      <div className="doc-controls">
        <select value={payappId} onChange={(e) => setPayappId(e.target.value)}>
          {invoices.map((inv) => (
            <option key={inv.payapp_id} value={inv.payapp_id}>
              {inv.payapp_id}
              {inv.n_seeded > 0 ? ` (${inv.n_seeded} planted)` : " (clean)"}
            </option>
          ))}
        </select>
        <div className="doc-tabs">
          <button
            className={tab === "payapp" ? "active" : ""}
            onClick={() => setTab("payapp")}
          >
            Pay application
          </button>
          <button
            className={tab === "contract" ? "active" : ""}
            onClick={() => setTab("contract")}
          >
            Contract
          </button>
        </div>
      </div>
      <pre className="doc">{text}</pre>
    </div>
  );
}

function FindingRow({ f }: { f: MatchedFinding }) {
  const label = f.status === "tp" ? "CAUGHT" : f.status === "fn" ? "MISSED" : "FALSE +";
  const text =
    f.status === "fp" ? f.agent_explanation || "Agent flagged an issue that was not planted."
    : f.truth_explanation;
  return (
    <div className="finding">
      <span className={`f-status ${f.status}`}>{label}</span>
      <span className="f-line">{f.line_no}</span>
      <span className="f-type">{TYPE_LABELS[f.error_type] ?? f.error_type}</span>
      <span className="f-text">
        {text} {f.dollar_impact > 0 && <span className="impact">({usd(f.dollar_impact)})</span>}
      </span>
    </div>
  );
}

function InvoiceRow({ inv }: { inv: InvoiceResult }) {
  const [open, setOpen] = useState(false);
  const missed = inv.n_seeded - inv.n_caught;
  const verdict =
    inv.n_seeded === 0 && inv.n_false_positives === 0 ? ["pass", "CLEAN ✓"]
    : missed === 0 && inv.n_false_positives === 0 ? ["pass", "ALL CAUGHT"]
    : missed > 0 ? ["fail", `${missed} MISSED`]
    : ["warn", `${inv.n_false_positives} FALSE +`];

  return (
    <div className={`ledger-row ${open ? "open" : ""}`}>
      <div className="ledger-main" onClick={() => setOpen(!open)}>
        <span className="caret">▶</span>
        <span className="pa-id">{inv.payapp_id}</span>
        <span className="pa-date">{inv.period_ending}</span>
        <span className="chips">
          {inv.n_seeded === 0 && <span className="chip clean">no planted errors</span>}
          {inv.n_caught > 0 && <span className="chip caught">{inv.n_caught} caught</span>}
          {missed > 0 && <span className="chip missed">{missed} missed</span>}
          {inv.n_false_positives > 0 && (
            <span className="chip fp">{inv.n_false_positives} false +</span>
          )}
        </span>
        <span className="num">{usd(inv.total_this_period)}</span>
        <span className="num risk">{inv.dollars_at_risk > 0 ? usd(inv.dollars_at_risk) : "·"}</span>
        <span className={`verdict ${verdict[0]}`}>{verdict[1]}</span>
      </div>
      {open && (
        <div className="drawer">
          {inv.details.length === 0 ? (
            <div className="empty-drawer">
              Nothing was planted here and the agent flagged nothing. A correct pass.
            </div>
          ) : (
            inv.details.map((f, i) => <FindingRow key={i} f={f} />)
          )}
        </div>
      )}
    </div>
  );
}

export default function App() {
  const [results, setResults] = useState<EvalResults | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/results.json")
      .then((r) => {
        if (!r.ok) throw new Error(`${r.status}`);
        return r.json();
      })
      .then(setResults)
      .catch(() =>
        setError("No results found. Run `python -m evals all` from the repo root first."),
      );
  }, []);

  if (error) return <div className="shell"><div className="error">{error}</div></div>;
  if (!results) return <div className="shell"><div className="loading">Loading results...</div></div>;

  const o = results.overall;
  const seeded = o.tp + o.fn;

  return (
    <>
      <div className="topbar">
        <div className="topbar-inner">
          <div className="brand">
            <span className="mark"><i /><i /><i /><i /></span>
            <h1>tieout/evals</h1>
          </div>
          <div className="runmeta">
            <span>agent <b>{results.agent_name}</b></span>
            {results.model && <span>model <b>{results.model}</b></span>}
            <span>seed <b>{results.dataset_seed}</b></span>
            <span>invoices <b>{results.n_invoices}</b></span>
          </div>
        </div>
      </div>

      <div className="shell">
        <div className="eyebrow">Eval infrastructure / invoice review</div>
        <p className="tagline">
          A test bench for an AI invoice reviewer. It generated {results.n_invoices}{" "}
          synthetic construction contracts and pay applications, planted{" "}
          <b>{seeded} known errors</b> while keeping the answer key, then had{" "}
          <b>{results.agent_name}</b> review each document pair. Below is its graded
          scorecard.
        </p>

        <div className="pipeline">
          <div className="step">
            <span className="n">01 / GENERATE</span>
            <h3>Exams with answer keys</h3>
            <p>
              Synthetic GMP contracts and pay apps with errors planted on purpose:
              overbilling, bad math, re-billed work. Every error is recorded in a
              ground-truth answer key.
            </p>
          </div>
          <div className="step">
            <span className="n">02 / REVIEW</span>
            <h3>The agent reads documents</h3>
            <p>
              Each contract and pay-app pair is reviewed as text, the way a human
              would read it. The agent reports every problem it finds: line, error
              type, dollar amount.
            </p>
          </div>
          <div className="step">
            <span className="n">03 / GRADE</span>
            <h3>Matched to ground truth</h3>
            <p>
              Right line and right error type counts as caught. Planted but
              unreported is missed. Flagged but never planted is a false alarm.
            </p>
          </div>
        </div>

        <div className="cards">
          <MetricCard
            label="Precision" value={pct(o.precision)}
            sub={`${o.tp} real / ${o.fp} false findings`}
            plain="When it raised a flag, how often was it right?"
          />
          <MetricCard
            label="Recall" value={pct(o.recall)} tone={o.recall < 0.8 ? "bad" : ""}
            sub={`${o.tp} of ${seeded} planted errors caught`}
            plain="Of everything planted, how much did it find?"
          />
          <MetricCard
            label="F1" value={pct(o.f1)} sub="harmonic mean of the two"
            plain="One number balancing precision and recall."
          />
          <MetricCard
            label="Dollar recall" value={pct(results.dollar_recall)} tone="money"
            sub={`${usd(results.dollars_caught)} of ${usd(results.dollars_at_risk)} at risk`}
            plain="The number a CFO cares about: money protected."
          />
        </div>

        <section className="section">
          <div className="eyebrow">By error class</div>
          <h2>Where the agent is strong, and where it is blind</h2>
          <div className="hint">
            Dark bars are precision, lighter bars recall. A red stub means the agent
            caught none of that class. A prompt change should move a specific row,
            and this view proves whether it did.
          </div>
          <ClassRows results={results} />
        </section>

        <section className="section">
          <div className="eyebrow">Sample documents</div>
          <h2>What the agent actually reads</h2>
          <div className="hint">
            The raw exam papers. Pick any pay application and compare it against its
            contract. Errors hide in plain sight: check a line's previous billed
            against the contract's certified-to-date, or look for lines that never
            existed in the schedule of values.
          </div>
          <DocViewer invoices={results.invoices} />
        </section>

        <section className="section">
          <div className="eyebrow">The test set</div>
          <h2>Invoice-by-invoice ledger</h2>
          <div className="hint">
            "$ at risk" is the value of the errors planted in each invoice. Click a
            row to see every finding matched against the answer key: caught, missed,
            or false alarm.
          </div>
          <div className="ledger">
            <div className="ledger-head">
              <span />
              <span>Pay application</span>
              <span>Period</span>
              <span>Findings</span>
              <span style={{ textAlign: "right" }}>Billed</span>
              <span style={{ textAlign: "right" }}>$ at risk</span>
              <span style={{ textAlign: "right" }}>Verdict</span>
            </div>
            {results.invoices.map((inv) => <InvoiceRow key={inv.payapp_id} inv={inv} />)}
          </div>
        </section>

        <footer className="foot">
          <span>tieout-evals · eval infrastructure for invoice-review agents</span>
          <span>run generated {results.generated_at}</span>
        </footer>
      </div>
    </>
  );
}
