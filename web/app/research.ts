export type FilingSet = { set_id: string; issuer: string; periods: [string, string] };
export type Filing = FilingSet & {
  cik: string;
  policy: string;
  evidence_version: string;
  documents: {
    accession: string; form: string; period_end: string; filed: string;
    accepted: string; available_at: string; url: string;
  }[];
  events: { accession: string; original: string; scope: string; locator: string; note: string }[];
};

export type Run = {
  filing?: Filing;
  run_id: string;
  decision_at: string;
  formula_version: string;
  snapshot_digest: string;
  answer: {
    status: "verified" | "abstained" | "blocked";
    summary: string;
    metrics: { fy1_pct: string; fy2_pct: string; delta_pp: string } | null;
    citations: string[];
  };
};

export type Replay = Run & {
  replay_status: "matched";
  inputs: {
    field: "revenue" | "operating_income";
    period: "FY1" | "FY2";
    value: string;
    locator: string;
    available_at: string;
    statement?: { label: string; table: number; row: number; column: number; scale: number };
  }[];
};

export async function request<T>(url: string, payload?: object): Promise<T> {
  const response = await fetch(url, {
    cache: "no-store",
    ...(payload && {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }),
  });
  if (!response.ok) throw response;
  return response.json();
}
