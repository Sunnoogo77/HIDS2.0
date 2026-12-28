import { useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Plus, RefreshCw, Trash2 } from "lucide-react";
import { AddDialog, EssentialsDialog } from "../components/AddDialog";
import Print from "../components/Print";
import { Confirm, Empty, Head, Integrity, Loading, Pager, Segments } from "../components/ui";
import { useData } from "../context/data";
import { useSession } from "../context/session";
import { useToast } from "../context/toast";
import { api } from "../lib/api";
import { ago, count, number } from "../lib/format";
import { useAction, useTitle } from "../lib/hooks";
import { FREQUENCY, PLURAL, STATUS, needsReview } from "../lib/labels";

const PAGE = 50;
const STATES = {
  "": () => true, review: needsReview, ok: (i) => i.integrity === "ok", idle: (i) => i.status !== "active",
};
const ORDER = { missing: 0, changed: 0, error: 1, pending: 2, ok: 3 };

function Address({ item, isAdmin, onRemove, onScan, onFrequency }) {
  const seen = item.last_status || {};
  return (
    <tr>
      <td><div className="target"><div><code>{item.ip}</code><small>{item.hostname}</small></div></div></td>
      <td>{seen.error ? "Relevé impossible" : seen.checked_at === undefined ? "En attente" : seen.is_active ? "Connectée" : "Aucune connexion"}</td>
      <td>{isAdmin ? (
        <select aria-label={`Fréquence de contrôle de ${item.ip}`} value={item.frequency} onChange={(e) => onFrequency(item, e.target.value)}>
          {Object.entries(FREQUENCY).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
      ) : FREQUENCY[item.frequency]}</td>
      <td>{ago(item.last_scan)}</td>
      <td>{isAdmin && <div className="row-actions">
        <button className="ghost icon" aria-label={`Contrôler ${item.ip} maintenant`} onClick={() => onScan(item)}><RefreshCw size={16} /></button>
        <button className="ghost icon" aria-label={`Retirer ${item.ip}`} onClick={() => onRemove(item)}><Trash2 size={16} /></button></div>}</td>
    </tr>
  );
}

export default function Watch() {
  useTitle("Surveillance");
  const { paths, ips, hosts, host, loaded, reload } = useData();
  const { isAdmin } = useSession();
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const [dialog, setDialog] = useState(null);
  const [removing, setRemoving] = useState(null);
  const kind = params.get("type") || "", state = params.get("etat") || "", text = params.get("q") || "";
  const page = Number(params.get("page")) || 1;
  const set = (changes) => setParams((old) => {
    const next = new URLSearchParams(old);
    for (const [k, v] of Object.entries({ page: "", ...changes })) if (v) next.set(k, v); else next.delete(k);
    return next;
  }, { replace: true });

  const isIp = kind === "ip";
  const rows = useMemo(() => {
    const q = text.toLowerCase();
    return (isIp ? ips : paths)
      .filter((i) => isIp || ((!kind || i.kind === kind) && (STATES[state] || STATES[""])(i)))
      .filter((i) => `${i.path || i.ip} ${i.hostname || ""} ${i.host_name || ""}`.toLowerCase().includes(q))
      .sort((a, b) => (isIp ? 0 : ORDER[a.integrity] - ORDER[b.integrity] || a.path.localeCompare(b.path)));
  }, [paths, ips, isIp, kind, state, text]);

  const scan = useAction(async (item) => {
    await api.scan(PLURAL[item.kind], item.id);
    toast({ title: "Contrôle lancé", text: item.path || item.ip });
    setTimeout(reload, 1200);
  });
  const pace = useAction(async (item, frequency) => { await api.setFrequency("ips", item.id, frequency); reload(); });
  const remove = useAction(async () => {
    await api.remove(PLURAL[removing.kind], removing.id);
    setRemoving(null);
    reload();
  });

  if (!loaded) return <Loading />;
  const showHost = hosts?.length > 1 && !host && !isIp;
  const pages = Math.max(1, Math.ceil(rows.length / PAGE)), current = Math.min(page, pages);
  return (
    <>
      <Head title="Surveillance" actions={isAdmin && <>
        <button className="clear" onClick={() => setDialog("essentials")}>Surveiller l'essentiel</button>
        <button className="inverse" onClick={() => setDialog("add")}><Plus size={18} />Ajouter</button></>}>
        {count(paths.length, "fichier ou dossier", "fichiers et dossiers")}, {count(ips.length, "adresse IP", "adresses IP")}
      </Head>
      <div className="page">
        <div className="filters">
          <Segments label="Type" value={kind} onChange={(v) => set({ type: v, etat: "" })} options={[["", "Tout"], ["file", "Fichiers"], ["folder", "Dossiers"], ["ip", "Adresses IP"]]} />
          {!isIp && <select aria-label="État" value={state} onChange={(e) => set({ etat: e.target.value })}>
            <option value="">Tous les états</option><option value="review">À examiner</option><option value="ok">Conformes</option><option value="idle">En pause ou arrêtés</option></select>}
          <input type="search" aria-label="Filtrer" placeholder="Filtrer par chemin" value={text} onChange={(e) => set({ q: e.target.value })} />
        </div>
        {(scan.error || pace.error) && <p className="error-text">{scan.error || pace.error}</p>}
        {!rows.length ? (
          <Empty title={isIp && !ips.length ? "Aucune adresse surveillée" : paths.length ? "Aucun élément ne correspond" : "Rien n'est encore surveillé"}
            action={isAdmin && !paths.length && !isIp && <button className="primary" onClick={() => setDialog("essentials")}>Surveiller l'essentiel</button>}>
            {isIp ? "Le HIDS peut signaler quand une adresse se connecte à cette machine." : !paths.length && "Commencez par les fichiers que les attaquants modifient le plus souvent."}
          </Empty>
        ) : (
          <div className="table-box">
            <table className="stackable">
              <thead><tr><th>{isIp ? "Adresse" : "Élément"}</th>{showHost && <th>Machine</th>}<th>État</th><th>Contrôle</th><th>Dernier passage</th><th><span className="hidden">Actions</span></th></tr></thead>
              <tbody>
                {rows.slice((current - 1) * PAGE, current * PAGE).map((i) => (isIp
                  ? <Address key={i.key} item={i} isAdmin={isAdmin} onScan={scan.run} onFrequency={pace.run} onRemove={setRemoving} />
                  : (
                    <tr key={i.key} className={needsReview(i) ? "alert" : ""}>
                      <td><Link className="target" to={`/surveillance/${PLURAL[i.kind]}/${i.id}`}>
                        <Print hash={i.integrity === "missing" ? null : i.current_hash || i.reference_hash} size={30} className={`int-${i.integrity}`} />
                        <div><code>{i.path}</code><small>{i.kind === "folder" ? `Dossier, ${count(i.entry_count, "entrée")}` : "Fichier"}{i.reference_version > 1 && `, référence v${i.reference_version}`}</small></div></Link></td>
                      {showHost && <td>{i.host_name || "Ce serveur"}</td>}
                      <td><Integrity state={i.integrity} /></td>
                      <td>{i.status === "active" ? FREQUENCY[i.frequency] : <em>{STATUS[i.status]}</em>}</td>
                      <td>{ago(i.last_scan)}</td>
                      <td>{isAdmin && <div className="row-actions"><button className="ghost icon" aria-label={`Contrôler ${i.path} maintenant`} onClick={() => scan.run(i)}><RefreshCw size={16} /></button></div>}</td>
                    </tr>
                  )))}
              </tbody>
            </table>
          </div>
        )}
        <Pager page={current} pages={pages} onChange={(p) => set({ page: p })} />
        {rows.length > PAGE && <p className="muted">{number(rows.length)} éléments</p>}
      </div>
      {dialog === "add" && <AddDialog initial={{ kind }} onClose={() => setDialog(null)} />}
      {dialog === "essentials" && <EssentialsDialog onClose={() => setDialog(null)} />}
      {removing && <Confirm title="Retirer de la surveillance ?" action="Retirer" onConfirm={remove.run} onClose={() => setRemoving(null)} busy={remove.busy} error={remove.error}>
        <p><code>{removing.ip}</code> ne sera plus contrôlée. Ce retrait est inscrit au journal.</p></Confirm>}
    </>
  );
}
