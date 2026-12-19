import { useState } from "react";
import { request, type Filing, type Run, type Replay } from "./research";

export function FilingDetails({ filing }: { filing: Filing }) {
  const [open, setOpen] = useState(false);
  return (
    <div className="filings">
      <button className="link" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Hide filings" : "Inspect filings"}
      </button>
      {open && <div className="proof">
        <h3>Archived filings · CIK {filing.cik}</h3>
        <p>Eligible at 05:00 UTC on the day after filing, never before acceptance.
          This rule does not establish the exact public release time.</p>
        {!filing.documents.length && <p>No documents were eligible at this decision time.</p>}
        {filing.documents.map(doc => {
          const event = filing.events.find(item => item.accession === doc.accession);
          return <section key={doc.accession} className="filing">
            <div className="row"><h4>{doc.form} · {doc.period_end}</h4><code>{doc.accession}</code></div>
            <small>Filed {doc.filed} · Accepted {doc.accepted}</small>
            <small>Eligible {doc.available_at.replace("T", " ").replace("Z", " UTC")}</small>
            <code>{doc.url}</code>
            {event && <>
              <p><strong>{event.scope === "non_financial" ? "Reviewed: no financial change" :
                `Reviewed scope: ${event.scope}`}</strong> · Original {event.original}</p>
              <p>{event.note}</p>
              <code>{event.locator}</code>
            </>}
          </section>;
        })}
        <small>{filing.evidence_version}</small>
      </div>}
    </div>
  );
}

export function Evidence({ run, onMismatch }: { run: Run; onMismatch: () => void }) {
  const [replay, setReplay] = useState<Replay>();
  const [pending, setPending] = useState(false);
  const [failed, setFailed] = useState(false);

  async function toggle() {
    if (replay) return setReplay(undefined);
    setPending(true);
    setFailed(false);
    try {
      const saved = await request<Replay>(`/api/runs/${run.run_id}/replay`, {});
      if (saved.replay_status !== "matched" || saved.snapshot_digest !== run.snapshot_digest
          || saved.run_id !== run.run_id || saved.formula_version !== run.formula_version) {
        onMismatch();
      } else {
        setReplay(saved);
      }
    } catch (error) {
      if (error instanceof Response && (error.status === 404 || error.status === 409)) onMismatch();
      else setFailed(true);
    } finally {
      setPending(false);
    }
  }

  return (
    <div className="evidence">
      <button className="link" onClick={toggle} aria-expanded={!!replay} disabled={pending}>
        {pending ? "Checking sources…" : replay ? "Hide calculation" : "Show calculation"}
        <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><path d="m3 6 5 5 5-5" /></svg>
      </button>
      {failed && <p role="alert">Could not load the calculation. Try again.</p>}
      {replay && (
        <div className="proof">
          <h3>Operating income / Revenue × 100</h3>
          <p>Amounts in {run.filing ? "USD" : "millions of USD"}. Change is calculated before rounding.</p>
          {(["FY1", "FY2"] as const).map((period, index) => {
            const entries = replay.inputs.filter(input => input.period === period);
            const income = entries.find(item => item.field === "operating_income")!;
            const revenue = entries.find(item => item.field === "revenue")!;
            return (
              <section key={period} className={run.filing ? "source archived" : "source"}>
                <h4>{run.filing?.periods[index] ?? period} <span>{income.value} / {revenue.value}</span></h4>
                <div>
                  {[income, revenue].map(item => (
                    <div key={item.locator}>
                      <span>{item.field === "operating_income" ? "Operating income" : "Revenue"}
                        {item.statement && <small>Table {item.statement.table}, row {item.statement.row},
                          column {item.statement.column}</small>}
                      </span>
                      <code>{item.locator}</code>
                    </div>
                  ))}
                  <small>Available {income.available_at.replace("T", " ").replace("Z", " UTC")}</small>
                </div>
              </section>
            );
          })}
          <small>Replay matched · {replay.formula_version}</small>
        </div>
      )}
    </div>
  );
}
