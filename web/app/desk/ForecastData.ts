import { request } from "../research";
import type { ReviewResult } from "./ForecastReview";
import type { Summary } from "./ForecastScores";

export const endpoint = "/api/desk/forecast";
export const route = "/?tool=forecast";
export const link = (id: string) => `${route}&record=${encodeURIComponent(id)}`;
export const focus = (node: HTMLElement | null) => node?.focus();
export const utc = (s: string) => s.replace("T", " ").replace(/Z$/, " UTC");
export const decisionTime = (s: string) => utc(s).replace(/:00 UTC$/, " UTC");
export type Value = number | null;
const dollars = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const rate = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 2 });
export const usd = (n?: Value) => n == null ? "—" : dollars.format(n);
export const pct = (n?: Value) => n == null ? "—" : rate.format(n);
export const signed = (n: Value | undefined, format = pct) => (n != null && n > 0 ? "+" : "") + format(n);

const labels: Record<string, string> = {
  fictional: "Fictional simulation", reconstruction: "Historical reconstruction",
  as_of: "Historical as-of research", simulated: "Simulated", forward: "Forward shadow",
  holdout: "Holdout", shadow: "Forward shadow",
};
export const cohort = (mode: string) => Object.hasOwn(labels, mode) ? labels[mode] : mode;
export type Dataset = { id: string; name: string; mode: string; cuts: string[]; symbols: number };
export type RunDraft = { action: "run"; dataset_id: string; cuts: string[] };
export const defaultRun = (dataset: Dataset): RunDraft =>
  ({ action: "run", dataset_id: dataset.id, cuts: dataset.cuts.slice(-8) });
export type ReviewDraft = {
  action: "review"; parent_id: string; symbol: string; cut: string; mode: "none" | "local" | "copilot";
};
export type Draft = RunDraft | ReviewDraft;
type ReportRequest = Omit<RunDraft, "action"> & (
  { action: "run" | "holdout" | "shadow" } | { action: "resolve" | "correct"; parent_id: string }
);
export type Preview = {
  preview_digest: string; mode: string; cutoffs: string[]; rows: number; gaps: number;
  cost: string | null; outbound: object | null; warning: string; feature_coverage?: Record<string, number>;
};
export type Prediction = {
  point: Value; probability: Value; bear: Value; base: Value; bull: Value; n: number; reason: string | null;
  direction: "up" | "down" | "flat" | null; probability_call: "up" | "down" | null;
};
export type Evidence = {
  id: string; label: string; value: unknown; source: string; url?: string; locator?: string;
  period?: string; unit?: string; available_at?: string;
};
export type Case = {
  symbol: string; cut: string; end: string; price: Value; actual: Value; status: string;
  cutoff: string; observed_cut: string | null; observed_end: string; challenger_reason: string | null;
  reason: string | null; predictions: Record<string, Prediction>; original?: Record<string, Value>;
  errors: Record<string, { dollars: Value; percentage: Value; return_error: Value } | null>;
  evidence: Evidence[]; cohort?: string;
};
type RecordInfo = {
  id: string; action: ReportRequest["action"] | "review"; status: string; created_at: string; dataset_id: string;
  review_status?: string;
};
export type Progress = { id: string; status: string; done: number; total: number };
export type Catalog = { datasets: Dataset[]; records: RecordInfo[]; progress: Progress[] };
export type RunResult = { cases: Case[]; summary: Summary; manifest: object; cohort?: string };
type Receipt = RecordInfo & {
  mode: string; evidence_mode?: string; basis?: string | null; cohort?: string; digest?: string;
};
export type StrategyReport = {
  id: string; parent_id: string; parent_digest: string; engine: string; symbols: string[]; benchmark: string;
  initial_cash: number; fee: number; slippage_bps: number; sessions: number; first: string; last: string;
  quarters: { cut: string; first: string; end: string }[];
  models: Record<string, {
    scored: number; mape: Value; direction: Value; within10: Value;
    total_return: Value; cagr: Value; max_drawdown: Value; orders: Value; values: number[];
    periods?: { scored: number; mape: Value; return: Value }[];
  }>;
};
export type Run = Receipt & {
  action: ReportRequest["action"]; request: ReportRequest; result: RunResult; strategy_reports?: StrategyReport[];
};
export type Review = Receipt & { action: "review"; cutoff: string; request: ReviewDraft; result: ReviewResult };
export type Saved = Run | Review | (Receipt & {
  status: "failed" | "interrupted"; request: ReportRequest | ReviewDraft;
  result: { reason?: string; error?: string; done?: number } | null;
});
export const completed = (record: Saved): record is Run | Review => record.status === "completed";

export class Unverified extends Error {}

export function verify(record: Saved, id: string, expected?: Saved["request"]) {
  if (record?.id !== id || record.request?.action !== record.action ||
      !["run", "review", "shadow", "holdout", "resolve", "correct"].includes(record.action) ||
      !["completed", "failed", "interrupted"].includes(record.status) ||
      (expected && Object.entries(expected).some(([key, value]) =>
        JSON.stringify(Reflect.get(record.request, key)) !== JSON.stringify(value)))) throw new Unverified();
  if (completed(record)) {
    if (record.action === "review") {
      if (!record.request.parent_id || record.request.mode !== record.result?.mode ||
          !record.result.arms || !record.result.factors) throw new Unverified();
    } else if (record.request.dataset_id !== record.dataset_id || !Array.isArray(record.result?.cases) ||
        !record.result.summary?.models || !record.result.manifest) throw new Unverified();
  }
  return record;
}

export async function read(id: string, replay?: Saved) {
  if (!/^[\da-f-]{36}$/.test(id)) throw new Unverified();
  const saved = await request<Saved>(`${endpoint}/${id}${replay ? "/replay" : ""}`, replay ? {} : undefined);
  if (replay && (saved.dataset_id !== replay.dataset_id || saved.action !== replay.action ||
      saved.mode !== replay.mode || saved.status !== replay.status || saved.digest !== replay.digest)) throw new Unverified();
  return verify(saved, id, replay?.request);
}
