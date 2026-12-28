import { useCallback, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { ArrowLeft, Equal, EqualNot, Lightbulb, Pause, Play, RefreshCw, Trash2 } from "lucide-react";
import EventList from "../components/EventList";
import HashText from "../components/HashText";
import Print from "../components/Print";
import { Confirm, Field, Integrity, Loading, Pager, Problem } from "../components/ui";
import { useData } from "../context/data";
import { useSession } from "../context/session";
import { useToast } from "../context/toast";
import { api } from "../lib/api";
import { ago, count, fieldValue, modeWarning, when } from "../lib/format";
import { useAction, useLoad, useTitle } from "../lib/hooks";
import { CHANGE, FIELD, FREQUENCY, SINGULAR, STATUS, techniqueUrl } from "../lib/labels";

const PAGE = 25;
const ORIGIN = { initial: "relevée automatiquement", migration: "complétée après la version 2.0", legacy: "importée de la version 2.0" };

function State({ title, note, hash, against, tone }) {
  return (
    <div className={`state ${tone}`}>
      <Print hash={hash} size={132} />
      <h3>{title}</h3>
      <p>{note}</p>
      <HashText hash={hash} against={against} />
    </div>
  );
}

function Compare({ item, references }) {
  const first = references[0], current = references.at(-1);
  const observed = item.integrity === "missing" ? null : item.current_hash;
  if (!first) return <p className="muted">La première empreinte sera relevée au prochain passage.</p>;
  // Le hash d'un fichier ne couvre que son contenu ; la signature inclut droits et propriétaire.
  const drift = first.signature !== current.signature;
  const differs = ["changed", "missing"].includes(item.integrity);
  const sameContent = differs && observed === item.reference_hash;
  const Link1 = drift ? EqualNot : Equal, Link2 = differs ? EqualNot : Equal;
  return (
    <div className="compare">
      <State title="Première empreinte" hash={item.original_hash} tone="origin" note={`Le ${when(first.created_at)}. Jamais effacée.`} />
      <Link1 className="sign" size={34} aria-label={drift ? "différente de" : "égale à"} />
      <State title={`Référence v${current.version}`} hash={item.reference_hash} against={item.original_hash} tone="reference"
        note={current.version === 1 ? "Aucun changement validé depuis le début." : `Validée par ${current.created_by}, ${ago(current.created_at)}.`} />
      <Link2 className={differs ? "sign bad" : "sign"} size={34} aria-label={differs ? "différente de" : "égale à"} />
      <State title="État observé" hash={observed} against={item.reference_hash} tone={differs ? "altered" : "same"}
        note={item.integrity === "missing" ? "Cet élément n'existe plus." : sameContent ? "Même contenu, mais ses propriétés ont changé." : `Relevé ${ago(item.last_scan)}.`} />
    </div>
  );
}

function Change({ change, root }) {
  const fields = change.change === "modified" || change.change === "moved" ? change.fields : [];
  const warning = modeWarning(change.before?.mode, change.after?.mode);
  return (
    <li>
      <p><b className={`change-${change.change}`}>{CHANGE[change.change]}</b><code>{change.path === "." ? root : change.path}</code></p>
      {change.change === "moved" && change.before?.path && <p className="muted">Auparavant <code>{change.before.path}</code></p>}
      {fields.length > 0 && (
        <div className="table-box"><table className="compact">
          <thead><tr><th>Propriété</th><th>Avant</th><th>Maintenant</th></tr></thead>
          <tbody>{fields.map((f) => <tr key={f}><td>{FIELD[f] || f}</td><td><code>{fieldValue(f, change.before?.[f])}</code></td><td><code className="now">{fieldValue(f, change.after?.[f])}</code></td></tr>)}</tbody>
        </table></div>
      )}
      {warning && <p className="error-text">{warning}</p>}
    </li>
  );
}

function Accept({ plural, id, diff, onDone }) {
  const [reason, setReason] = useState("");
  const toast = useToast();
  const { run, busy, error } = useAction(async () => {
    // La signature désigne l'état affiché ici : s'il a bougé depuis, le serveur refuse.
    const made = await api.accept(plural, id, diff.signature, reason.trim());
    toast({ title: `Référence v${made.version} enregistrée`, text: "Les précédentes sont conservées." });
    onDone();
  });
  return (
    <form className="accept" onSubmit={(e) => { e.preventDefault(); run(); }}>
      <h3>Ce changement est-il légitime ?</h3>
      <ul><li>Savez-vous qui l'a fait, et quand ?</li><li>Une mise à jour ou une intervention était-elle prévue ?</li><li>Le contenu du fichier est-il celui attendu ?</li></ul>
      <p>Si oui, il devient la nouvelle référence. Sinon, ne validez pas : rétablissez le fichier et enquêtez.</p>
      <Field label="Motif, inscrit au journal"><input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Mise à jour d'OpenSSH du 28 décembre" maxLength={1000} /></Field>
      {error && <Problem error={error} />}
      <button className="primary" disabled={busy || reason.trim().length < 3}>Valider comme nouvelle référence</button>
    </form>
  );
}

export default function Item() {
  const { plural, id } = useParams();
  const { isAdmin } = useSession();
  const { reload: reloadAll } = useData();
  const go = useNavigate();
  const toast = useToast();
  const [page, setPage] = useState(1);
  const [removing, setRemoving] = useState(false);

  const load = useCallback(async () => {
    if (!["files", "folders"].includes(plural)) throw new Error("Élément introuvable");
    const [item, diff, history] = await Promise.all([
      // Un élément retiré garde son historique, consultable ici.
      api.item(plural, id).catch((e) => { if (e.status === 404) return null; throw e; }),
      api.changes(plural, id).catch((e) => ({ failed: e.message, changes: [], changes_total: 0 })),
      api.history(plural, id, { page, limit: PAGE }),
    ]);
    return { item, diff, history };
  }, [plural, id, page]);
  const { data, error, reload } = useLoad(load, 10_000);
  useTitle(data?.history.path || "Élément");

  const refresh = () => { reload(); reloadAll(); };
  const act = useAction(async (call) => { await call(); refresh(); });
  const remove = useAction(async () => { await api.remove(plural, id); reloadAll(); go("/surveillance"); });

  if (!data) return error ? <div className="page"><Problem error={error} retry={reload} /></div> : <Loading />;
  const { item, diff, history } = data;
  const active = item?.status === "active";
  const pages = Math.max(1, Math.ceil(history.events_total / PAGE));
  const later = history.references.slice(1).reverse();

  return (
    <>
      <header className="head item-head">
        <div>
          <Link to="/surveillance"><ArrowLeft size={16} />Surveillance</Link>
          <h1><code>{history.path}</code></h1>
          <p>{item ? <><Integrity state={item.integrity} />{SINGULAR[plural] === "folder" && `${count(item.entry_count, "entrée")}. `}{item.host_name && `Sur ${item.host_name}. `}{active ? "Contrôle actif." : `Surveillance ${STATUS[item.status].toLowerCase()}.`}</> : "Retiré de la surveillance. Son historique est conservé."}</p>
        </div>
        {item && isAdmin && (
          <div className="actions">
            <select aria-label="Fréquence de contrôle" value={item.frequency} disabled={act.busy} onChange={(e) => act.run(() => api.setFrequency(plural, id, e.target.value))}>
              {Object.entries(FREQUENCY).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
            <button className="clear" disabled={act.busy} onClick={() => act.run(() => api.setStatus(plural, id, active ? "paused" : "active"))}>
              {active ? <><Pause size={16} />Suspendre</> : <><Play size={16} />Reprendre</>}</button>
            <button className="clear icon" aria-label="Retirer de la surveillance" onClick={() => setRemoving(true)}><Trash2 size={16} /></button>
            <button className="inverse" disabled={act.busy} onClick={() => act.run(async () => {
              await api.scan(plural, id);
              toast({ title: "Contrôle lancé" });
              await new Promise((done) => setTimeout(done, 900));
            })}><RefreshCw size={16} />Contrôler maintenant</button>
          </div>
        )}
      </header>
      <div className="page">
        {act.error && <Problem error={act.error} />}
        {item?.last_error && <Problem error={`Ce contrôle échoue : ${item.last_error}`} />}
        {diff.failed && item && <Problem error={diff.failed} />}
        {item && <Compare item={item} references={history.references} />}

        <div className={diff.changes_total && isAdmin ? "columns" : ""}>
          {item && (
            <section>
              <h2>{diff.changes_total ? count(diff.changes_total, "changement depuis la référence", "changements depuis la référence") : "Aucun changement depuis la référence"}</h2>
              <ul className="changes">{diff.changes.map((c) => <Change key={`${c.change}${c.path}`} change={c} root={item.path} />)}</ul>
              {diff.changes_total > diff.changes.length && <p className="muted">Les {diff.changes.length} premiers sont affichés.</p>}
            </section>
          )}
          {diff.changes_total > 0 && isAdmin && <Accept key={diff.signature} plural={plural} id={id} diff={diff} onDone={refresh} />}
        </div>

        {diff.sensitive && (
          <section className="why">
            <Lightbulb size={26} />
            <div><h2>Pourquoi surveiller : {diff.sensitive.title.toLowerCase()}</h2><p>{diff.sensitive.why}</p>
              <p>{diff.sensitive.techniques.map((t) => <a key={t.id} href={techniqueUrl(t.id)} target="_blank" rel="noreferrer">{t.id} {t.name}</a>)}</p></div>
          </section>
        )}

        <section>
          <h2>Toutes les références</h2>
          <ol className="versions">
            {[...later, ...history.references.slice(0, 1)].map((r) => (
              <li key={r.version}>
                <Print hash={r.hash} size={40} />
                <div><strong>v{r.version}{r.version === 1 && ", première empreinte"}</strong>
                  <p>{r.origin === "accepted" ? <>Validée par {r.created_by} : « {r.reason} »</> : <>Empreinte {ORIGIN[r.origin] || r.origin}</>}</p>
                  <small>{when(r.created_at)}</small></div>
                <code>{r.hash.slice(0, 16)}</code>
              </li>
            ))}
          </ol>
        </section>

        <section><h2>Ce qui s'est passé</h2><EventList events={history.events} /><Pager page={page} pages={pages} onChange={setPage} /></section>
      </div>
      {removing && <Confirm title="Retirer de la surveillance ?" action="Retirer" onClose={() => setRemoving(false)} onConfirm={remove.run} busy={remove.busy} error={remove.error}>
        <p><code>{history.path}</code> ne sera plus contrôlé. Ses références et son historique sont conservés, et le retrait est inscrit au journal.</p></Confirm>}
    </>
  );
}
