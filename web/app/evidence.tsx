import { useState } from "react";
import { request, type Run, type Replay } from "./research";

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
      if (error instanceof Response && error.status === 409) onMismatch();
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
          <p>Amounts in millions of USD. Change is calculated before rounding.</p>
          {(["FY1", "FY2"] as const).map(period => {
            const entries = replay.inputs.filter(input => input.period === period);
            const income = entries.find(item => item.field === "operating_income")!;
            const revenue = entries.find(item => item.field === "revenue")!;
            return (
              <section key={period} className="source">
                <h4>{period} <span>{income.value} / {revenue.value}</span></h4>
                <div>
                  <div>Operating income <code>{income.locator}</code></div>
                  <div>Revenue <code>{revenue.locator}</code></div>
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
