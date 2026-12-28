import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Check, Play, Plus, RotateCcw } from "lucide-react";
import { AddDialog } from "../components/AddDialog";
import HashText from "../components/HashText";
import Print from "../components/Print";
import { Head, Segments, Severity } from "../components/ui";
import { useData } from "../context/data";
import { useSession } from "../context/session";
import { coveredBy, suggestion } from "../lib/catalog";
import { count, modeWarning, number } from "../lib/format";
import { useTitle } from "../lib/hooks";
import { techniqueUrl } from "../lib/labels";
import { DRIFT, SCENARIOS, played } from "../lib/scenarios";
import { differingBits, sha256 } from "../lib/sha256";

const TABS = [["empreinte", "L'empreinte"], ["attaques", "Rejouer une attaque"], ["memoire", "La première référence"], ["fichiers", "Fichiers visés"]];
const SAMPLE = "PermitRootLogin no\nPasswordAuthentication no\nAllowUsers alice";

function Lab() {
  const [text, setText] = useState(SAMPLE);
  const before = sha256(SAMPLE), now = sha256(text);
  const bits = differingBits(before, now);
  return (
    <section>
      <h2>Changez une seule lettre</h2>
      <p className="lead">Un hash résume un fichier en 64 caractères. Le même contenu donne toujours le même hash, et la moindre retouche le bouleverse. Pour savoir qu'un fichier a changé, il suffit donc de garder son hash.</p>
      <div className="lab">
        <div className="editor">
          <label htmlFor="lab">sshd_config, à modifier librement</label>
          <textarea id="lab" rows={6} spellCheck="false" value={text} onChange={(e) => setText(e.target.value)} />
          <div className="actions">
            <button onClick={() => setText(text.replace("RootLogin no", "RootLogin yes"))} disabled={!text.includes("RootLogin no")}>Autoriser root</button>
            <button onClick={() => setText(`${text} `)}>Ajouter une espace</button>
            <button onClick={() => setText(SAMPLE)} disabled={!bits}><RotateCcw size={16} />Rétablir</button>
          </div>
        </div>
        <div className={bits ? "pair altered" : "pair"}>
          <figure><Print hash={before} size={150} /><figcaption>Au départ</figcaption></figure>
          <figure><Print hash={now} size={150} /><figcaption>Maintenant</figcaption></figure>
          <p aria-live="polite">{bits ? <><b>{bits} bits sur 256</b> ont basculé. Quelle que soit la retouche, c'est toujours environ la moitié.</> : <><b>Identiques.</b> Aucun bit n'a changé.</>}</p>
        </div>
      </div>
      <HashText hash={now} against={before} />
      <h3>Ce que le hash ne dit pas</h3>
      <ul className="points">
        <li>Il dit qu'un fichier a changé, pas qui l'a changé ni pourquoi. C'est à vous de décider si c'est légitime.</li>
        <li>Il ne voit que l'état au moment du contrôle. Entre deux passages, un fichier peut être modifié puis remis en place ; le HIDS le repère à l'heure de réécriture, sans savoir ce qu'il contenait.</li>
        <li>Il ne vaut que si la référence est saine. Prendre l'empreinte d'une machine déjà compromise revient à certifier l'intrus.</li>
      </ul>
    </section>
  );
}

function Attacks() {
  const [id, setId] = useState(SCENARIOS[0].id);
  const [done, setDone] = useState(false);
  const s = SCENARIOS.find((x) => x.id === id);
  const lines = done ? played(s) : (s.lines || []).map((text) => ({ text, sign: " " }));
  const before = s.lines && sha256(s.lines.join("\n"));
  const after = sha256(lines.filter((l) => l.sign !== "-").map((l) => l.text).join("\n"));
  const mode = done && s.attack.mode ? s.attack.mode : s.mode;
  return (
    <section>
      <h2>Mettez-vous à la place de l'attaquant</h2>
      <p className="lead">Une fois entré, il veut revenir, monter en droits et rester discret. Presque toujours, cela passe par un fichier. Ceci est une simulation : rien n'est modifié sur la machine.</p>
      <div className="attack">
        <ul className="choices">{SCENARIOS.map((x) => <li key={x.id}><button aria-pressed={x.id === id} onClick={() => { setId(x.id); setDone(false); }}>{x.title}<code>{x.path}</code></button></li>)}</ul>
        <div className="stage">
          <div className="file">
            <header><code>{s.path}</code><code className={done && s.attack.mode ? "now" : ""}>{!s.lines && !done ? "" : mode}</code></header>
            <pre>{lines.length ? lines.map((l, i) => <span key={i} className={{ "+": "plus", "-": "minus" }[l.sign] || ""}>{l.sign} {l.text}{"\n"}</span>) : <span className="muted">Ce fichier n'existe pas encore.</span>}</pre>
          </div>
          <div className={done ? "pair altered" : "pair"}>
            <figure><Print hash={before} size={104} /><figcaption>Référence</figcaption></figure>
            <figure><Print hash={done ? after : before} size={104} /><figcaption>Observé</figcaption></figure>
          </div>
          {done ? (
            <div className="verdict">
              <p><Severity level={s.severity} /><strong>{s.lines ? s.attack.mode ? "Les droits du fichier ont changé" : "Le contenu du fichier a changé" : "Un fichier est apparu"}</strong></p>
              {s.attack.mode && <p className="error-text">{modeWarning(s.mode, s.attack.mode)}</p>}
              <h3>Ce que cherche l'attaquant</h3><p>{s.goal}</p>
              <h3>Ce qu'il faut vérifier</h3><p>{s.check}</p>
              <p><a href={techniqueUrl(s.technique[0])} target="_blank" rel="noreferrer">MITRE ATT&amp;CK {s.technique[0]}, {s.technique[1]}</a></p>
              <button onClick={() => setDone(false)}><RotateCcw size={16} />Rétablir le fichier</button>
            </div>
          ) : <button className="danger" onClick={() => setDone(true)}><Play size={16} />Simuler l'attaque</button>}
        </div>
      </div>
    </section>
  );
}

function Memory() {
  const [step, setStep] = useState(4);
  const [first, setFirst] = useState(false);
  const base = first ? 0 : Math.max(0, step - 1);
  const against = DRIFT[base].lines, now = DRIFT[step].lines;
  const differences = now.filter((l, i) => l !== against[i]).length;
  return (
    <section>
      <h2>Pourquoi la première empreinte ne s'efface jamais</h2>
      <p className="lead">Voici un même fichier, modifié et validé quatre fois. Chaque changement, pris seul, paraît raisonnable. Comparez maintenant avec le point de départ.</p>
      <ol className="steps">{DRIFT.map((d, i) => (
        <li key={i}><button aria-pressed={i === step} onClick={() => setStep(i)}><Print hash={sha256(d.lines.join("\n"))} size={56} /><strong>v{i + 1}</strong><span>{d.reason}</span></button></li>))}</ol>
      <Segments label="Comparer avec" value={first ? "first" : "previous"} onChange={(v) => setFirst(v === "first")} options={[["previous", "Avec la version précédente"], ["first", "Avec la première empreinte"]]} />
      <div className="file"><header><code>/etc/ssh/sshd_config</code><span>v{base + 1} comparée à v{step + 1}</span></header>
        <pre>{now.map((l, i) => (l === against[i] ? <span key={i}>{"  "}{l}{"\n"}</span> : [<span key={`${i}a`} className="minus">- {against[i]}{"\n"}</span>, <span key={`${i}b`} className="plus">+ {l}{"\n"}</span>]))}</pre></div>
      <p className="conclusion">{!differences ? "Aucune différence : c'est le point de départ." : first
        ? `${count(differences, "ligne a changé", "lignes ont changé")} depuis l'installation.${step === 4 ? " Le serveur accepte maintenant root par mot de passe, et personne ne l'a jamais décidé en une fois." : ""}`
        : `${count(differences, "ligne a changé", "lignes ont changé")} depuis la dernière validation.`}</p>
      <p>C'est la raison d'être de la règle du HIDS : valider un changement ajoute une version, sans toucher aux précédentes. Le chemin complet reste visible, avec le nom et le motif de chaque validation.</p>
    </section>
  );
}

function Catalog() {
  const { catalog, paths } = useData();
  const { isAdmin } = useSession();
  const [filter, setFilter] = useState("all");
  const [adding, setAdding] = useState(null);
  const rows = catalog.map((c) => ({ ...c, by: coveredBy(c, paths) }));
  const covered = rows.filter((r) => r.by).length;
  const shown = rows.filter((r) => filter === "all" || (filter === "covered") === !!r.by);
  return (
    <section>
      <h2>Les fichiers que les attaquants visent</h2>
      <p className="lead">{number(covered)} des {number(rows.length)} entrées de ce catalogue sont couvertes par votre surveillance. Un dossier couvre tout ce qu'il contient.</p>
      <Segments label="Couverture" value={filter} onChange={setFilter} options={[["all", "Tous"], ["missing", "Non surveillés"], ["covered", "Surveillés"]]} />
      <ul className="catalog">{shown.map((r) => (
        <li key={r.pattern}>
          <div><code>{r.pattern}</code><h3>{r.title}</h3></div>
          <div><p>{r.why}</p><p>{r.techniques.map((t) => <a key={t.id} href={techniqueUrl(t.id)} target="_blank" rel="noreferrer">{t.id} {t.name}</a>)}</p></div>
          {r.by ? <span className="tag int-ok"><Check size={14} />Surveillé</span>
            : isAdmin ? <button onClick={() => setAdding(suggestion(r))}><Plus size={16} />Surveiller</button> : <span className="tag">Non surveillé</span>}
        </li>))}</ul>
      {adding && <AddDialog initial={adding} onClose={() => setAdding(null)} />}
    </section>
  );
}

export default function Learn() {
  useTitle("Comprendre");
  const [params, setParams] = useSearchParams();
  const tab = TABS.some(([k]) => k === params.get("volet")) ? params.get("volet") : "empreinte";
  return (
    <>
      <Head title="Comprendre">Comment une empreinte trahit une intrusion, et quels fichiers protéger d'abord.</Head>
      <div className="page learn">
        <Segments label="Volet" value={tab} onChange={(v) => setParams({ volet: v })} options={TABS} />
        {tab === "empreinte" && <Lab />}{tab === "attaques" && <Attacks />}{tab === "memoire" && <Memory />}{tab === "fichiers" && <Catalog />}
      </div>
    </>
  );
}
