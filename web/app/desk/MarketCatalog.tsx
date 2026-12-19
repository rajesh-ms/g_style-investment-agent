import { useEffect, useState } from "react";
import { request } from "../research";

export type Feed = { feed_id: string; label: string; symbols: string[]; first_session: string; last_session: string };

export function useMarketCatalog() {
  const [catalog, setCatalog] = useState<{ feeds: Feed[] } | { error: string }>();

  useEffect(() => {
    if (catalog) return;
    let cancelled = false;
    request<{ feeds: Feed[] }>("/api/desk/market/catalog").then(({ feeds }) => {
      if (cancelled) return;
      const text = (v: unknown) => typeof v === "string" && v.trim().length > 0;
      if (!Array.isArray(feeds) || !feeds.every(f => f && text(f.feed_id) && text(f.label) &&
        text(f.first_session) && text(f.last_session) && Array.isArray(f.symbols) &&
        f.symbols.length && f.symbols.every(text))) throw new Error();
      setCatalog({ feeds });
    }).catch(failure => {
      if (!cancelled) setCatalog({ error: failure instanceof Response && failure.status === 409
        ? "Could not verify the market catalog. Check the local archive."
        : "Could not load the market catalog. Check the local server." });
    });
    return () => { cancelled = true; };
  }, [catalog]);

  if (!catalog) return { feeds: undefined, notice: <p role="status">Loading market catalog…</p> };
  if ("feeds" in catalog) return { feeds: catalog.feeds, notice: null };
  return { feeds: undefined, notice: <div className="row title">
    <p role="alert">{catalog.error}</p>
    <button type="button" className="link" onClick={() => setCatalog(undefined)}>Retry market catalog</button>
  </div> };
}
