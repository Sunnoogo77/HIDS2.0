import { useCallback, useState } from "react";
import { Link } from "react-router-dom";
import { ArrowRight, Plus, ShieldAlert, Unplug } from "lucide-react";
import ActivityChart from "../components/ActivityChart";
import { EssentialsDialog } from "../components/AddDialog";
import Print from "../components/Print";
import { Integrity, Loading, Segments, Severity } from "../components/ui";
import { useData } from "../context/data";
import { useSession } from "../context/session";
import { api } from "../lib/api";
import { coveredBy, explain } from "../lib/catalog";
import { ago, count, number } from "../lib/format";
import { useLoad, useTitle } from "../lib/hooks";
import { INTEGRITY, PLURAL, needsReview } from "../lib/labels";

const WALL_MAX = 240;
const RANK = { changed: 0, missing: 0, error: 1 };

function headline(paths, review) {
  if (!paths.length) return "Aucun fichier n'est encore surveillé";
  if (!review.length) {
    return paths.every((p) => p.integrity === "pending") ? "Première prise d'empreintes en cours" : "Toutes les empreintes correspondent";
  }
  const altered = review.filter((p) => p.integrity !== "error").length;
  if (!altered) return `${count(review.length, "élément n'est plus vérifié", "éléments ne sont plus vérifiés")}`;
  return `${count(altered, "empreinte ne correspond plus", "empreintes ne correspondent plus")}`;
}

function Wall({ paths }) {
  const size = paths.length <= 14 ? "large" : paths.length <= 48 ? "medium" : "small";
  // Au-delà de la limite, ce qui a changé reste toujours visible.
  const shown = paths.length <= WALL_MAX ? paths
    : [...paths.filter(needsReview), ...paths.filter((p) => !needsReview(p))].slice(0, WALL_MAX);
  return (
    <>
      <ul className={`wall ${size}`}>
        {shown.map((p) => (
          <li key={p.key}>
            <Link to={`/surveillance/${PLURAL[p.kind]}/${p.id}`} className={`seal ${p.integrity}`} title={`${p.path}\n${INTEGRITY[p.integrity]}`}
              aria-label={`${p.path}, ${INTEGRITY[p.integrity]}`}>
              <Print hash={p.integrity === "missing" ? null : p.current_hash || p.reference_hash} />
              {size !== "small" && <span>{p.path.split(/[\\/]/).filter(Boolean).pop() || p.path}</span>}
            </Link>
          </li>
        ))}
      </ul>
      {paths.length > WALL_MAX && <p><Link to="/surveillance">Voir les {number(paths.length)} éléments</Link></p>}
    </>
  );
}

export default function Overview() {
  useTitle("Vue d'ensemble");
  const { paths, health, alerts, hosts, host, catalog, loaded } = useData();
  const { isAdmin } = useSession();
  const [days, setDays] = useState(14);
  const [adding, setAdding] = useState(false);
  const activity = useLoad(useCallback(() => api.activity({ days, host_id: host }), [days, host]), 60_000);

  if (!loaded) return <Loading />;
  const review = paths.filter(needsReview)
    .sort((a, b) => RANK[a.integrity] - RANK[b.integrity] || (b.changed_at || "").localeCompare(a.changed_at || ""));
  const last = paths.reduce((max, p) => (p.last_scan > max ? p.last_scan : max), "");
  const active = paths.filter((p) => p.status === "active").length;
  const linux = catalog.filter((c) => !c.pattern.startsWith("c:"));
  const uncovered = linux.filter((c) => !coveredBy(c, paths));
  // Le même statut que la page Machines : les deux ne peuvent pas se contredire.
  const offline = (hosts || []).filter((h) => h.status === "offline").map((h) => h.name);
  const machine = hosts?.find((h) => h.id === host)?.name || (hosts?.length > 1 ? `${number(hosts.length)} machines` : health.host_name);

  return (
    <>
      <section className="hero">
        <div className="hero-text">
          <p>{machine}</p>
          <h1>{headline(paths, review)}</h1>
          <p>{paths.length > 0 && <>{count(active, "élément contrôlé", "éléments contrôlés")} sur {number(paths.length)}, dernier passage {ago(last)}.</>}</p>
          {isAdmin && uncovered.length > 0 && paths.length < 5 && <button className="inverse" onClick={() => setAdding(true)}><Plus size={18} />Surveiller l'essentiel</button>}
        </div>
        <Wall paths={paths} />
      </section>

      {!health.ok && (
        <section className="warning">
          <ShieldAlert size={22} />
          <div>
            <strong>La surveillance est incomplète.</strong>
            <p>{[
              !health.scheduler_running && "Le moteur est arrêté.",
              health.overdue.length > 0 && `${count(health.overdue.length, "analyse")} en retard.`,
              health.failing.length > 0 && `${count(health.failing.length, "élément illisible", "éléments illisibles")}.`,
            ].filter(Boolean).join(" ") || "Le moteur ne donne plus signe de vie."}</p>
          </div>
          <Link className="button" to="/reglages">Voir l'état du moteur</Link>
        </section>
      )}

      {offline.length > 0 && (
        <section className="warning">
          <Unplug size={22} />
          <div><strong>{count(offline.length, "machine ne répond plus", "machines ne répondent plus")}.</strong>
            <p>{offline.join(", ")}. Un agent muet peut être en panne, ou avoir été arrêté par un intrus.</p></div>
          <Link className="button" to="/machines">Voir les machines</Link>
        </section>
      )}

      <div className="columns">
        <section>
          <header><h2>À examiner</h2>{review.length > 5 && <Link to="/surveillance?etat=review">Tout voir</Link>}</header>
          {!review.length && <p className="muted">Rien pour l'instant. Une modification apparaîtra ici avec ce qu'elle peut signifier.</p>}
          <ul className="review">
            {review.slice(0, 5).map((p) => (
              <li key={p.key}>
                <Link to={`/surveillance/${PLURAL[p.kind]}/${p.id}`}>
                  <Print hash={p.integrity === "missing" ? null : p.current_hash} size={44} />
                  <div>
                    <code>{p.path}</code>
                    <p>{p.integrity === "error" ? p.last_error : explain(catalog, p.path)?.why || "Il ne correspond plus à sa référence."}</p>
                    <small><Integrity state={p.integrity} />{p.changed_at && ago(p.changed_at)}{hosts?.length > 1 && !host && p.host_name && ` sur ${p.host_name}`}</small>
                  </div>
                  <ArrowRight size={18} />
                </Link>
              </li>
            ))}
          </ul>
        </section>

        <section>
          <header><h2>Alertes par jour</h2><Segments label="Période" value={days} onChange={setDays} options={[[7, "7 j"], [14, "14 j"], [30, "30 j"]]} /></header>
          {activity.data ? <ActivityChart items={activity.data.items} days={days} /> : activity.error ? <p className="muted">{activity.error.message}</p> : <Loading />}
        </section>

        <section>
          <header><h2>Dernières alertes</h2><Link to="/journal?alerts=true">Ouvrir le journal</Link></header>
          {!alerts.length && <p className="muted">Aucune alerte enregistrée.</p>}
          <ul className="feed">
            {alerts.slice(0, 6).map((e) => <li key={e.id}><Severity level={e.severity} /><p>{e.message}</p><time dateTime={e.time}>{ago(e.time)}</time></li>)}
          </ul>
        </section>

        <section>
          <header><h2>Couverture des fichiers visés</h2><Link to="/apprendre?volet=fichiers">Voir le catalogue</Link></header>
          <p className="figure"><b>{number(linux.length - uncovered.length)}</b> chemins sensibles sur {number(linux.length)} sont surveillés</p>
          <div className="cells" aria-hidden="true">{linux.map((c) => <i key={c.pattern} className={uncovered.includes(c) ? "" : "on"} title={c.pattern} />)}</div>
          {uncovered.length > 0 && <ul className="gaps">{uncovered.slice(0, 3).map((c) => <li key={c.pattern}><code>{c.pattern}</code> {c.why}</li>)}</ul>}
          {isAdmin && uncovered.length > 0 && <button onClick={() => setAdding(true)}><Plus size={16} />Compléter la surveillance</button>}
        </section>
      </div>
      {adding && <EssentialsDialog onClose={() => setAdding(false)} />}
    </>
  );
}
