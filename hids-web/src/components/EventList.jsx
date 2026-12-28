import { useState } from "react";
import { Link } from "react-router-dom";
import { ChevronDown } from "lucide-react";
import { ACTION, CHANGE, PLURAL, techniqueUrl } from "../lib/labels";
import { count, longDay, dayKey, time, when } from "../lib/format";
import HashText from "./HashText";
import { Severity } from "./ui";

function Details({ event }) {
  const { target, original, reference, observed, changes = [], changes_total: total, actor, techniques = [] } = event;
  return (
    <div className="event-details">
      <dl>
        <dt>Machine</dt><dd>{event.host.name}</dd>
        {event.observed_at && <><dt>Relevé le</dt><dd>{when(event.observed_at)}</dd></>}
        <dt>Auteur</dt><dd>{actor?.name || (actor?.type === "anonymous" ? "Inconnu" : "Le moteur")}{actor?.ip && ` depuis ${actor.ip}`}</dd>
        {original?.hash && <><dt>Première</dt><dd><HashText hash={original.hash} /></dd></>}
        {reference?.hash && <><dt>Référence v{reference.version}</dt><dd><HashText hash={reference.hash} /></dd></>}
        {observed?.hash && <><dt>Observée</dt><dd><HashText hash={observed.hash} against={reference?.hash} /></dd></>}
        {event.details?.reason && <><dt>Motif</dt><dd>{event.details.reason}</dd></>}
        {techniques.length > 0 && <><dt>MITRE ATT&amp;CK</dt><dd>{techniques.map((t) => (
          <a key={t.id} href={techniqueUrl(t.id)} target="_blank" rel="noreferrer">{t.id} {t.name}</a>))}</dd></>}
      </dl>
      {changes.length > 0 && (
        <ul className="mini-changes">
          {changes.slice(0, 12).map((c) => <li key={c.path}><b className={`change-${c.change}`}>{CHANGE[c.change]}</b><code>{c.path === "." ? target?.path : c.path}</code></li>)}
          {total > 12 && <li className="muted">et {count(total - 12, "autre changement", "autres changements")}</li>}
        </ul>
      )}
      <div className="row">
        {target?.path && target.id && <Link className="button" to={`/surveillance/${PLURAL[target.kind]}/${target.id}`}>Ouvrir l'élément</Link>}
        <details><summary>Événement brut ({event.schema})</summary><pre>{JSON.stringify(event, null, 2)}</pre></details>
      </div>
    </div>
  );
}

/** Événements regroupés par jour, chacun dépliable. */
export default function EventList({ events, showHost }) {
  const [open, setOpen] = useState(null);
  return (
    <ol className="events">
      {events.map((e, i) => {
        const day = dayKey(e.time);
        return (
          <li key={e.id}>
            {(!i || dayKey(events[i - 1].time) !== day) && <h3>{longDay(e.time)}</h3>}
            <button className="event" aria-expanded={open === e.id} onClick={() => setOpen(open === e.id ? null : e.id)}>
              <time dateTime={e.time}>{time(e.time)}</time>
              <Severity level={e.severity} />
              <span><strong>{ACTION[e.action] || e.action}{showHost && <em> sur {e.host.name}</em>}</strong>{e.message}</span>
              <ChevronDown size={18} />
            </button>
            {open === e.id && <Details event={e} />}
          </li>
        );
      })}
    </ol>
  );
}
