import { useEffect, useMemo, useState } from "react";
import { Pause, Play } from "lucide-react";
import { Empty, Head, Problem, Segments } from "../components/ui";
import { api, socketUrl } from "../lib/api";
import { ago, count, number } from "../lib/format";
import { useTitle } from "../lib/hooks";

const SHOWN = 200;
const address = (ip, port) => (ip ? `${ip.includes(":") ? `[${ip}]` : ip}${port ? `:${port}` : ""}` : "aucune");
const STATE = { ESTABLISHED: "Établie", LISTEN: "En écoute", TIME_WAIT: "Fermeture", CLOSE_WAIT: "Fermeture", SYN_SENT: "Ouverture", SYN_RECV: "Ouverture", NONE: "Sans état" };

/** Flux en direct ; si le WebSocket est bloqué (proxy), relevé toutes les trois secondes. */
function useConnections(paused) {
  const [state, setState] = useState({ items: new Map(), mode: "opening", running: null, error: null });
  useEffect(() => {
    if (paused) return;
    let stopped = false, failures = 0, timer, socket;

    const apply = (m) => setState((s) => {
      if (m.engine_running === false) return { ...s, running: false, items: new Map(), error: null };
      const items = m.snapshot ? new Map() : new Map(s.items);
      for (const item of [...(m.added || []), ...(m.updated || [])]) items.set(item.key, item);
      for (const key of m.removed || []) items.delete(key);
      return { ...s, items, running: m.engine_running ?? s.running, error: m.error || null };
    });
    const poll = async () => {
      try {
        const r = await api.connections({ limit: 2000 });
        if (!stopped) apply({ ...r, snapshot: true, added: r.items });
      } catch (e) {
        if (!stopped) setState((s) => ({ ...s, error: e.message }));
      }
      if (!stopped) timer = setTimeout(poll, 3000);
    };
    const connect = () => {
      socket = new WebSocket(`${socketUrl("/ws/network")}?interval_ms=1000`);
      socket.onopen = () => { failures = 0; setState((s) => ({ ...s, mode: "live" })); };
      socket.onmessage = (e) => apply(JSON.parse(e.data));
      socket.onclose = () => {
        if (stopped) return;
        if (++failures >= 3) { setState((s) => ({ ...s, mode: "poll" })); poll(); } else timer = setTimeout(connect, 1000 * failures);
      };
    };
    connect();
    return () => { stopped = true; clearTimeout(timer); socket.close(); };
  }, [paused]);
  return state;
}

export default function Network() {
  useTitle("Connexions réseau");
  const [paused, setPaused] = useState(false);
  const [view, setView] = useState("all");
  const [text, setText] = useState("");
  const { items, mode, running, error } = useConnections(paused);

  const all = useMemo(() => [...items.values()], [items]);
  const remote = new Set(all.map((c) => c.raddr_ip).filter(Boolean)).size;
  const programs = useMemo(() => {
    const totals = new Map();
    for (const c of all) totals.set(c.process_name || "Inconnu", (totals.get(c.process_name || "Inconnu") || 0) + 1);
    return [...totals].sort((a, b) => b[1] - a[1]).slice(0, 6);
  }, [all]);
  const rows = useMemo(() => {
    const q = text.trim().toLowerCase();
    return all
      .filter((c) => view === "all" || (view === "listen" ? c.status === "LISTEN" : c.status === "ESTABLISHED"))
      .filter((c) => [c.laddr_ip, c.laddr_port, c.raddr_ip, c.raddr_port, c.process_name, c.pid, c.proto].join(" ").toLowerCase().includes(q))
      .sort((a, b) => b.first_seen.localeCompare(a.first_seen) || a.key.localeCompare(b.key));
  }, [all, text, view]);

  const status = paused ? "Affichage en pause" : { live: "En direct", poll: "Relevé toutes les 3 secondes", opening: "Connexion au flux…" }[mode];
  return (
    <>
      <Head title="Connexions réseau" actions={<button className="clear" onClick={() => setPaused(!paused)}>{paused ? <Play size={16} /> : <Pause size={16} />}{paused ? "Reprendre" : "Figer l'affichage"}</button>}>
        {status}. Qui parle avec cette machine, et par quel programme.
      </Head>
      <div className="page">
        {error && <Problem error={error === "psutil_failed" ? "Le système refuse la lecture des connexions." : `Relevé impossible : ${error}`} />}
        {running === false ? <Empty title="La surveillance est arrêtée">Les connexions sont relevées dès qu'au moins un élément est surveillé.</Empty> : (!error || all.length > 0) && (
          <>
            <div className="network-top">
              <dl className="numbers">
                <div><dd>{number(all.filter((c) => c.status === "ESTABLISHED").length)}</dd><dt>établies</dt></div>
                <div><dd>{number(all.filter((c) => c.status === "LISTEN").length)}</dd><dt>ports en écoute</dt></div>
                <div><dd>{number(remote)}</dd><dt>adresses distantes</dt></div>
              </dl>
              <ul className="bars" aria-label="Connexions par programme">
                {programs.map(([name, n]) => <li key={name}><span>{name}</span><i style={{ width: `${(n / programs[0][1]) * 100}%` }} /><b>{number(n)}</b></li>)}
              </ul>
            </div>
            <div className="filters">
              <Segments label="Connexions" value={view} onChange={setView} options={[["all", "Toutes"], ["open", "Établies"], ["listen", "En écoute"]]} />
              <input type="search" aria-label="Filtrer" placeholder="Adresse, port, programme" value={text} onChange={(e) => setText(e.target.value)} />
            </div>
            <div className="table-box"><table className="stackable">
              <thead><tr><th>Programme</th><th>Adresse locale</th><th>Adresse distante</th><th>État</th><th>Vue</th></tr></thead>
              <tbody>{rows.slice(0, SHOWN).map((c) => (
                <tr key={c.key}><td><strong>{c.process_name || "Inconnu"}</strong>{c.pid && <small> n° {c.pid}</small>}</td><td><code>{address(c.laddr_ip, c.laddr_port)}</code></td>
                  <td><code>{address(c.raddr_ip, c.raddr_port)}</code></td><td>{STATE[c.status] || c.status} <small>{c.proto?.toUpperCase()}</small></td><td>{ago(c.first_seen)}</td></tr>))}</tbody>
            </table></div>
            <p className="muted">{rows.length > SHOWN ? `Les ${SHOWN} plus récentes sur ${number(rows.length)}` : count(rows.length, "connexion")}</p>
          </>
        )}
      </div>
    </>
  );
}
