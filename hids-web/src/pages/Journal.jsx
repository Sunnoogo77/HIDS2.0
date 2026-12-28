import { useCallback, useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Download } from "lucide-react";
import EventList from "../components/EventList";
import { Empty, Head, Loading, Pager, Problem, Segments } from "../components/ui";
import { useData } from "../context/data";
import { api } from "../lib/api";
import { count, download } from "../lib/format";
import { useAction, useLoad, useTitle } from "../lib/hooks";
import { CATEGORY, SEVERITY } from "../lib/labels";

export default function Journal() {
  useTitle("Journal");
  const { host, hosts } = useData();
  const [params, setParams] = useSearchParams();
  const filters = { alerts: params.get("alerts"), severity: params.get("severity"), category: params.get("category"), contains: params.get("contains") };
  const page = Number(params.get("page")) || 1;
  const key = JSON.stringify({ ...filters, host_id: host });
  const set = useCallback((changes) => setParams((old) => {
    const next = new URLSearchParams(old);
    for (const [k, v] of Object.entries({ page: "", ...changes })) if (v) next.set(k, v); else next.delete(k);
    return next;
  }, { replace: true }), [setParams]);

  // La recherche attend une pause dans la frappe.
  const applied = filters.contains || "";
  const [text, setText] = useState(applied);
  useEffect(() => setText(applied), [applied]);
  useEffect(() => {
    if (text === applied) return;
    const timer = setTimeout(() => set({ contains: text }), 350);
    return () => clearTimeout(timer);
  }, [text, applied, set]);

  const { data, error, reload } = useLoad(useCallback(() => api.events({ ...JSON.parse(key), page, limit: 50 }), [key, page]), page === 1 ? 10_000 : 0);
  const save = useAction(async () => {
    const lines = [];
    for (let p = 1, pages = 1; p <= pages && p <= 20; p++) {
      const part = await api.events({ ...JSON.parse(key), page: p, limit: 1000 });
      pages = part.page_count;
      lines.push(...part.items.map((e) => JSON.stringify(e)));
    }
    download("journal-hids.jsonl", lines.join("\n") + "\n", "application/x-ndjson");
  });

  return (
    <>
      <Head title="Journal" actions={<button className="clear" disabled={save.busy || !data?.total} onClick={save.run}><Download size={16} />{save.busy ? "Préparation…" : "Exporter"}</button>}>
        Chaque événement est scellé avec le précédent. Rien ne s'efface d'ici.
      </Head>
      <div className="page">
        <div className="filters">
          <Segments label="Portée" value={filters.alerts || ""} onChange={(v) => set({ alerts: v, severity: "" })} options={[["", "Tout"], ["true", "Alertes"]]} />
          <select aria-label="Gravité" value={filters.severity || ""} onChange={(e) => set({ severity: e.target.value, alerts: "" })}>
            <option value="">Toutes les gravités</option>{Object.entries(SEVERITY).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <select aria-label="Catégorie" value={filters.category || ""} onChange={(e) => set({ category: e.target.value })}>
            <option value="">Toutes les catégories</option>{Object.entries(CATEGORY).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          <input type="search" aria-label="Chercher dans le journal" placeholder="Chemin, compte, adresse, technique…" value={text} maxLength={200} onChange={(e) => setText(e.target.value)} />
        </div>
        {(error || save.error) && <Problem error={error || save.error} retry={reload} />}
        {!data && !error && <Loading />}
        {data && <p className="muted" role="status">{count(data.total, "événement")}</p>}
        {data && !data.items.length && <Empty title="Aucun événement ne correspond">Élargissez les filtres pour en voir davantage.</Empty>}
        {data && <EventList events={data.items} showHost={hosts?.length > 1 && !host} />}
        {data && <Pager page={page} pages={data.page_count} onChange={(p) => { set({ page: p }); scrollTo(0, 0); }} />}
      </div>
    </>
  );
}
