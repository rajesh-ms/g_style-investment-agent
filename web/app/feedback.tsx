import { useEffect, useState, type FormEvent } from "react";
import { request } from "./research";

type Receipt = { feedback_id: string };
type Submission = { submission_id: string; category: string; note: string };

export function Feedback({ runId, onDraft }: { runId: string; onDraft: (dirty: boolean) => void }) {
  const url = `/api/runs/${runId}/feedback`;
  const [receipts, setReceipts] = useState(new Set<string>());
  const [loadFailed, setLoadFailed] = useState(false);
  const [open, setOpen] = useState(false);
  const [category, setCategory] = useState("missing_evidence");
  const [note, setNote] = useState("");
  const [retry, setRetry] = useState<Submission>();
  const retryId = retry?.category === category && retry.note === note.trim() ? retry.submission_id : null;
  const [status, setStatus] = useState<"idle" | "sending" | "received" | "failed">("idle");

  useEffect(() => {
    let active = true;
    request<Receipt[]>(url).then(list => {
      if (active) setReceipts(current => new Set([...current, ...list.map(r => r.feedback_id)]));
    }).catch(() => { if (active) setLoadFailed(true); });
    return () => { active = false; };
  }, [url]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!note.trim() || status === "sending") return;
    const payload = { submission_id: retryId || crypto.randomUUID(), category, note: note.trim() };
    setStatus("sending");
    try {
      const receipt = await request<Receipt>(url, payload);
      setReceipts(current => new Set(current).add(receipt.feedback_id));
      setStatus("received");
      setNote("");
      onDraft(false);
      setRetry(undefined);
      setOpen(false);
    } catch {
      setStatus("failed");
      setRetry(payload);
    }
  }

  const sending = status === "sending";
  return (
    <div className="feedback">
      <div className="row">
        <button className="link" aria-expanded={open} disabled={sending}
          onClick={() => { setOpen(!open); if (status === "received") setStatus("idle"); }}>
          {open ? "Close report" : "Report an issue"}
        </button>
        {receipts.size > 0 && (
          <span className="count">{receipts.size} {receipts.size === 1 ? "receipt" : "receipts"}</span>
        )}
      </div>
      {loadFailed && <p role="alert">Could not load earlier receipts. Reload to try again.</p>}
      {status === "received" && (
        <p role="status"><strong>Feedback received</strong>. The saved answer is unchanged.</p>
      )}
      {open && (
        <form onSubmit={submit} onChange={() => setStatus("idle")}>
          <label>Category
            <select value={category} onChange={e => setCategory(e.target.value)} disabled={sending}>
              <option value="missing_evidence">Missing evidence</option>
              <option value="incorrect_fact">Incorrect fact</option>
              <option value="presentation">Presentation</option>
            </select>
          </label>
          <label>Note
            <textarea maxLength={500} required value={note} rows={3} disabled={sending}
              onChange={e => {
                setNote(e.target.value);
                onDraft(!!e.target.value.trim());
              }} aria-describedby="note-help" />
          </label>
          <small id="note-help">Up to 500 characters. Saved locally with this run.</small>
          {status === "failed" && <p role="alert">Receipt not confirmed. Retry to check delivery.</p>}
          <button className="primary" disabled={!note.trim() || sending}>
            {sending ? "Sending…" : retryId ? "Retry feedback" : "Send feedback"}
          </button>
        </form>
      )}
    </div>
  );
}
