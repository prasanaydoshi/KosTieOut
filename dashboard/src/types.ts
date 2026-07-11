export type MatchStatus = "tp" | "fp" | "fn";

export interface MatchedFinding {
  line_no: string;
  error_type: string;
  status: MatchStatus;
  dollar_impact: number;
  agent_explanation: string;
  truth_explanation: string;
}

export interface InvoiceResult {
  payapp_id: string;
  application_no: number;
  period_ending: string;
  total_this_period: number;
  n_seeded: number;
  n_caught: number;
  n_false_positives: number;
  dollars_at_risk: number;
  dollars_caught: number;
  details: MatchedFinding[];
}

export interface ClassMetrics {
  error_type: string;
  tp: number;
  fp: number;
  fn: number;
  precision: number;
  recall: number;
  f1: number;
}

export interface EvalResults {
  agent_name: string;
  model: string | null;
  dataset_seed: number;
  n_invoices: number;
  generated_at: string;
  overall: ClassMetrics;
  by_class: ClassMetrics[];
  dollars_at_risk: number;
  dollars_caught: number;
  dollar_recall: number;
  invoices: InvoiceResult[];
}
