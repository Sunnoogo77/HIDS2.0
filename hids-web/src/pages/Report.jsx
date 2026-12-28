import { useCallback } from "react";
import { Download, Printer } from "lucide-react";
import Print from "../components/Print";
import { Head, Integrity, Loading, Problem, Severity } from "../components/ui";
import { useData } from "../context/data";
import { api } from "../lib/api";
import { coveredBy } from "../lib/catalog";
import { count, csv, dayKey, download, number, when } from "../lib/format";
import { useLoad, useTitle } from "../lib/hooks";
import { FREQUENCY, INTEGRITY, KIND, STATUS, needsReview } from "../lib/labels";

function toCsv(items) {
  const head = ["Machine", "Type", "Chemin", "État", "Surveillance", "Fréquence", "Dernier passage", "Version de la référence", "Première empreinte", "Référence", "Empreinte observée"];
  return csv([head, ...items.map((i) => [i.host_name, KIND[i.kind], i.path, INTEGRITY[i.integrity], STATUS[i.status], FREQUENCY[i.frequency],
    i.last_scan, i.reference_version, i.original_hash, i.reference_hash, i.current_hash])]);
}

export default function Report() {
  useTitle("Rapport");
  const { catalog, hosts, host } = useData();
  const { data, error, reload } = useLoad(useCallback(async () => ({ scope: host, content: await api.report({ host_id: host }) }), [host]));
  if (data?.scope !== host) return error ? <div className="page"><Problem error={error} retry={reload} /></div> : <Loading />;

  const { report, inventory, events, health } = data.content;
  const several = !host && hosts?.length > 1;
  const silent = (hosts || []).filter((h) => (!host || h.id === host) && ["offline", "revoked"].includes(h.status));
  const subject = several ? count(hosts.length, "machine") : hosts?.find((h) => h.id === host)?.name || report.host;
  const items = [...inventory.files.map((i) => ({ ...i, kind: "file" })), ...inventory.folders.map((i) => ({ ...i, kind: "folder" }))];
  const review = items.filter(needsReview);
  const linux = catalog.filter((c) => !c.pattern.startsWith("c:"));
  const covered = linux.filter((c) => coveredBy(c, items)).length;
  const name = `rapport-hids-${dayKey(report.generatedAt)}`;
  return (
    <>
      <Head title="Rapport" actions={<>
        <button className="clear" onClick={() => download(`${name}.json`, JSON.stringify(data.content, null, 2), "application/json")}><Download size={16} />JSON</button>
        <button className="clear" onClick={() => download(`${name}.csv`, toCsv(items), "text/csv")}><Download size={16} />Inventaire CSV</button>
        <button className="inverse" onClick={() => print()}><Printer size={16} />Imprimer</button></>}>
        L'état de la surveillance à un instant donné, à imprimer ou à archiver.
      </Head>
      <article className="page report">
        <header><h2>Intégrité des fichiers de {subject}</h2><p>Établi le {when(report.generatedAt)}, HIDS {report.version}</p></header>
        <p className="conclusion">{review.length ? `${count(review.length, "élément demande", "éléments demandent")} un examen sur ${number(items.length)}.` : items.length ? `Les ${number(items.length)} éléments surveillés correspondent à leur référence.` : "Aucun élément n'est surveillé."}
          {!health.ok && " La surveillance elle-même est incomplète."}</p>
        {silent.length > 0 && <p className="remark">Sans nouvelles de {silent.map((h) => `${h.name} (${h.last_seen ? `vue le ${when(h.last_seen)}` : "jamais vue"})`).join(", ")} : son dernier état connu n'est plus contrôlé.</p>}
        <dl className="numbers">
          <div><dd>{number(inventory.files.length)}</dd><dt>fichiers</dt></div><div><dd>{number(inventory.folders.length)}</dd><dt>dossiers</dt></div>
          <div><dd>{number(items.filter((i) => i.reference_version > 1).length)}</dd><dt>références renouvelées</dt></div><div><dd>{number(covered)}/{number(linux.length)}</dd><dt>chemins sensibles couverts</dt></div>
        </dl>
        {review.length > 0 && <section><h2>À examiner</h2><div className="table-box"><table className="stackable">
          <thead><tr><th>Élément</th>{several && <th>Machine</th>}<th>État</th><th>Depuis</th><th>Référence</th><th>Observé</th></tr></thead>
          <tbody>{review.map((i) => <tr key={i.kind + i.id}><td><code>{i.path}</code></td>{several && <td>{i.host_name}</td>}<td><Integrity state={i.integrity} /></td><td>{when(i.changed_at || i.last_scan)}</td>
            <td><code>{i.reference_hash?.slice(0, 12) || "aucune"}</code></td><td><code>{i.integrity === "missing" ? "absent" : i.current_hash?.slice(0, 12) || "aucune"}</code></td></tr>)}</tbody></table></div></section>}
        <section><h2>Inventaire</h2><div className="table-box"><table className="stackable">
          <thead><tr><th>Élément</th>{several && <th>Machine</th>}<th>État</th><th>Contrôle</th><th>Première empreinte</th></tr></thead>
          <tbody>{items.map((i) => <tr key={i.kind + i.id}><td><div className="target"><Print hash={i.original_hash} size={22} /><code>{i.path}</code></div></td>{several && <td>{i.host_name}</td>}<td><Integrity state={i.integrity} /></td>
            <td>{i.status === "active" ? FREQUENCY[i.frequency] : STATUS[i.status]}</td><td><code>{i.original_hash?.slice(0, 16) || "en attente"}</code></td></tr>)}</tbody></table></div></section>
        <section><h2>Dernières alertes</h2>{!events.length && <p className="muted">Aucune.</p>}
          <ul className="feed">{events.slice(0, 40).map((e) => <li key={e.id}><Severity level={e.severity} /><p>{several && e.host?.name ? `${e.host.name} : ` : ""}{e.message}</p><time>{when(e.time)}</time></li>)}</ul></section>
      </article>
    </>
  );
}
