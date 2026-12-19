import { useEffect, useState, type FormEvent } from "react";
import { request } from "./research";

type Receipt = { feedback_id: string };

export function Feedback({ runId }: { runId: string }) {
  const url = `/api/runs/${runId}/feedback`;
  const [receipts, setReceipts] = useState<Receipt[]>([]);
  const [loadFailed, setLoadFailed] = useState(false);
  const [open, setOpen] = useState(false);
  const [category, setCategory] = useState("missing_evidence");
  const [note, setNote] = useState("");
  const [retryId, setRetryId] = useState("");
  const [status, setStatus] = useState<"idle" | "sending" | "received" | "failed">("idle");

  useEffect(() => {
    let active = true;
    request<Receipt[]>(url).then(list => {
      if (active) setReceipts(current => current.length > list.length ? current : list);
    }).catch(() => { if (active) setLoadFailed(true); });
    return () => { active = false; };
  }, [url]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!note.trim() || status === "sending") return;
    const submission_id = retryId || crypto.randomUUID();
    setStatus("sending");
    try {
      const receipt = await request<Receipt>(url, { submission_id, category, note: note.trim() });
      setReceipts(list => list.some(r => r.feedback_id === receipt.feedback_id) ? list : [...list, receipt]);
      setStatus("received");
      setNote("");
      setRetryId("");
      setOpen(false);
    } catch {
      setStatus("failed");
      setRetryId(submission_id);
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
        {receipts.length > 0 && (
          <span className="count">{receipts.length} {receipts.length === 1 ? "receipt" : "receipts"}</span>
        )}
      </div>
      {loadFailed && <p role="alert">Could not load earlier receipts. Reload to try again.</p>}
      {status === "received" && (
        <p role="status"><strong>Feedback received</strong>. The saved answer is unchanged.</p>
      )}
      {open && (
        <form onSubmit={submit} onChange={() => { setRetryId(""); setStatus("idle"); }}>
          <label>Category
            <select value={category} onChange={e => setCategory(e.target.value)} disabled={sending}>
              <option value="missing_evidence">Missing evidence</option>
              <option value="incorrect_fact">Incorrect fact</option>
              <option value="presentation">Presentation</option>
            </select>
          </label>
          <label>Note
            <textarea maxLength={500} required value={note} rows={3} disabled={sending}
              onChange={e => setNote(e.target.value)} aria-describedby="note-help" />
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
