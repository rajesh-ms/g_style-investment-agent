import { useEffect, useRef, useState } from "react";
import { request } from "../research";
import {
  completed, defaultRun, endpoint, link, read, route, Unverified, verify,
  type Catalog, type Draft, type Preview, type Progress, type RunDraft, type Saved,
} from "./ForecastData";

type Confirmation = { draft: Draft; preview: Preview; id: string; dataset?: string; retry?: boolean };
const invalid = "Could not verify this record. Check the link and local evidence, then reopen it.";

export function useForecastJournal() {
  const [catalog, setCatalog] = useState<Catalog>();
  const [selection, setSelection] = useState<RunDraft>();
  const [current, setCurrent] = useState<Saved>();
  const [confirmation, setConfirmation] = useState<Confirmation>();
  const [busy, setBusy] = useState("Opening Forecast Lab…");
  const [error, setError] = useState("");
  const [matched, setMatched] = useState(false);
  const [progress, setProgress] = useState<Progress>();
  const active = useRef(false);

  useEffect(() => {
    let cancelled = false;
    active.current = true;
    const id = new URLSearchParams(location.search).get("record");
    Promise.allSettled([request<Catalog>(endpoint), id === null ? undefined : read(id)])
      .then(([list, record]) => {
        if (cancelled) return;
        if (list.status === "fulfilled") {
          const data = list.value;
          setCatalog(data);
          const first = data.datasets.find(d => d.id === "example") ?? data.datasets[0];
          if (first) setSelection(defaultRun(first));
        } else setError("Could not load the forecast catalog. Check the local server and reload.");
        if (record.status === "rejected") setError(invalid);
        else if (record.value) {
          const saved = record.value;
          setCurrent(saved);
          if (saved.action === "run" && "cuts" in saved.request) {
            setSelection({ action: "run", dataset_id: saved.dataset_id, cuts: saved.request.cuts });
          }
        }
        setBusy("");
      });
    return () => { cancelled = true; active.current = false; };
  }, []);

  const pending = busy && confirmation?.id;
  useEffect(() => {
    if (!pending) return;
    let cancelled = false;
    let timer: number;
    async function poll() {
      const list = await request<Catalog>(endpoint).catch(() => null);
      if (cancelled) return;
      if (list) setProgress(list.progress.find(item => item.id === pending));
      timer = window.setTimeout(poll, 1200);
    }
    void poll();
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [pending]);

  function discard() {
    setConfirmation(undefined);
    setError("");
    setMatched(false);
    setProgress(undefined);
  }

  function edit(next: RunDraft) {
    discard();
    setSelection(next);
    setCurrent(undefined);
    history.replaceState(null, "", route);
  }

  async function preview(draft: Draft) {
    if (busy) return;
    if (draft.action === "run") edit(draft);
    else discard();
    setBusy("Checking inputs…");
    try {
      const result = await request<Preview>(`${endpoint}/preview`, draft);
      if (!result.preview_digest || !Array.isArray(result.cutoffs) || result.outbound === undefined) throw Error();
      if (active.current) setConfirmation({ draft, preview: result, id: crypto.randomUUID(),
        dataset: draft.action === "run" ? draft.dataset_id : current?.dataset_id });
    } catch (failure) {
      if (!active.current) return;
      if (failure instanceof Response && [404, 409].includes(failure.status)) setCurrent(undefined);
      setError("Could not preview these inputs. Check the selection and local evidence, then try again.");
    } finally {
      if (active.current) setBusy("");
    }
  }

  async function confirm() {
    if (!confirmation || busy) return;
    const { draft, id, preview, dataset } = confirmation;
    setBusy(draft.action === "run" ? "Running forecasts…" : "Saving review…");
    setError("");
    try {
      const saved = verify(await request<Saved>(endpoint, {
        ...draft, submission_id: id, preview_digest: preview.preview_digest,
      }), id, draft);
      if (saved.action !== draft.action || saved.dataset_id !== dataset) throw new Unverified();
      if (!active.current) return;
      discard();
      setCurrent(saved);
      history.replaceState(null, "", link(saved.id));
      const item = completed(saved) && saved.action === "review" ? { ...saved, review_status: saved.result.status } : saved;
      setCatalog(list => list && { ...list, records: [item, ...list.records.filter(r => r.id !== saved.id)] });
    } catch (failure) {
      if (!active.current) return;
      if (failure instanceof Unverified) {
        discard();
        setCurrent(undefined);
        setError(invalid);
      } else if (failure instanceof Response && failure.status < 500 &&
          !(confirmation.retry && [404, 409].includes(failure.status))) {
        discard();
        if ([404, 409].includes(failure.status)) setCurrent(undefined);
        setError("Confirmation rejected. Reopen the evidence and preview the selection again.");
      } else {
        setCurrent(undefined);
        setProgress(undefined);
        setConfirmation({ ...confirmation, retry: true });
        setError("Save not confirmed. Retry without changes to check the same submission.");
      }
    } finally {
      if (active.current) setBusy("");
    }
  }

  async function replay() {
    if (!current || busy) return;
    discard();
    setBusy(completed(current) ? "Verifying saved evidence…" : "Verifying history integrity…");
    try {
      const reopened = await read(current.id, current);
      if (active.current) {
        setCurrent(reopened);
        setMatched(true);
      }
    } catch {
      if (active.current) {
        setCurrent(undefined);
        setError(invalid);
      }
    } finally {
      if (active.current) setBusy("");
    }
  }
  return { catalog, selection, current, confirmation, busy, error, matched, progress,
    edit, preview, confirm, discard, replay };
}
