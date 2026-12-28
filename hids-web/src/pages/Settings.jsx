import { useCallback, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { KeyRound, Pause, Play, ShieldCheck, Square, Trash2, UserPlus } from "lucide-react";
import { Confirm, Dialog, Empty, Field, Head, Loading, Problem, Segments } from "../components/ui";
import { useData } from "../context/data";
import { useSession } from "../context/session";
import { useToast } from "../context/toast";
import { api } from "../lib/api";
import { ago, count, number, when } from "../lib/format";
import { useAction, useLoad, useTitle } from "../lib/hooks";

const TABS = [["moteur", "Moteur"], ["preuves", "Preuves"], ["export", "Export SIEM"], ["comptes", "Comptes"]];
const SCOPES = [["file", "Fichiers"], ["folder", "Dossiers"], ["ip", "Adresses IP"]];
const MODE = { running: "En marche", paused: "En pause", stopped: "Arrêté" };
const MIN_PASSWORD = 12;

function Engine({ isAdmin }) {
  const { health, reload: reloadAll } = useData();
  const { data, error, reload } = useLoad(api.engineState, 10_000);
  const [stopping, setStopping] = useState(null);
  const act = useAction(async (scope, action) => { await api.engine(scope, action); setStopping(null); reload(); reloadAll(); });
  if (!data) return error ? <Problem error={error} retry={reload} /> : <Loading />;
  const label = (scope) => SCOPES.find(([k]) => k === scope)?.[1].toLowerCase();
  return (
    <>
      <section>
        <h2>{health?.ok ? "Le moteur surveille normalement" : "La surveillance est incomplète"}</h2>
        <p className="muted">Dernier signe de vie {ago(health?.heartbeat)}.</p>
        {health && !health.ok && <ul className="rows">
          {health.failing.map((i) => <li key={`f${i.kind}${i.id}`}><div><code>{i.target}</code><small>{i.error}</small></div></li>)}
          {health.overdue.map((i) => <li key={`r${i.kind}${i.id}`}><div><code>{i.target}</code><small>Analyse en retard</small></div></li>)}
        </ul>}
      </section>
      <section>
        <h2>Commandes groupées</h2>
        <p className="muted">Suspendre garde toutes les références : ce qui change pendant l'arrêt est signalé à la reprise.</p>
        <ul className="rows">
          {SCOPES.map(([scope, name]) => {
            const s = data[scope];
            return (
              <li key={scope}><div><strong>{name}</strong><small>{s.total ? `${MODE[s.mode]}, ${number(s.active)} sur ${number(s.total)}` : "Rien à surveiller"}</small></div>
                {isAdmin && s.total > 0 && <span className="actions">
                  {s.active < s.total && <button disabled={act.busy} onClick={() => act.run(scope, "resume")}><Play size={16} />Reprendre</button>}
                  {s.active > 0 && <button disabled={act.busy} onClick={() => setStopping([scope, "pause"])}><Pause size={16} />Suspendre</button>}
                  {s.stopped < s.total && <button disabled={act.busy} onClick={() => setStopping([scope, "stop"])}><Square size={16} />Arrêter</button>}</span>}</li>
            );
          })}
        </ul>
        {act.error && !stopping && <Problem error={act.error} />}
      </section>
      {stopping && <Confirm title={`${stopping[1] === "pause" ? "Suspendre" : "Arrêter"} la surveillance : ${label(stopping[0])} ?`} action={stopping[1] === "pause" ? "Suspendre" : "Arrêter"}
        onClose={() => setStopping(null)} onConfirm={() => act.run(...stopping)} busy={act.busy} error={act.error}>
        <p>Plus aucune alerte ne sera émise pour ces éléments jusqu'à la reprise. L'action est inscrite au journal à votre nom.</p></Confirm>}
    </>
  );
}

function Proofs() {
  const [result, setResult] = useState(null);
  const { run, busy, error } = useAction(async () => setResult(await api.verify()));
  return (
    <section>
      <h2>Le journal et les références sont-ils intacts ?</h2>
      <p>Chaque événement porte un sceau calculé avec celui du précédent. Modifier ou retirer une seule ligne, même directement dans la base, casse la chaîne. Le contrôle est fait chaque jour ; vous pouvez le relancer ici.</p>
      <button className="primary" disabled={busy} onClick={run}><ShieldCheck size={18} />{busy ? "Vérification…" : "Vérifier maintenant"}</button>
      {error && <Problem error={error} />}
      {result?.ok && <div className="note"><ShieldCheck size={18} /><p><strong>Tout est intact.</strong> {count(result.journal.checked, "événement vérifié", "événements vérifiés")} et {count(result.baselines.checked, "référence vérifiée", "références vérifiées")}.</p></div>}
      {result && !result.ok && <Problem error={`Falsification détectée : ${[result.journal.error, ...result.baselines.errors].filter(Boolean).join(" ; ")}`} />}
      <p className="muted">Limite connue : un attaquant devenu root sur ce serveur peut lire la clé et refaire les sceaux. L'export vers un SIEM garde une copie hors de sa portée.</p>
    </section>
  );
}

function Exports() {
  const { data, error, reload } = useLoad(api.exports, 10_000);
  if (!data) return error ? <Problem error={error} retry={reload} /> : <Loading />;
  if (!data.destinations.length) return <Empty title="Aucun SIEM n'est relié">L'export se règle dans le fichier <code>data/export.json</code> du serveur, volontairement hors de l'interface : un compte volé ne doit pas pouvoir couper la copie. Le guide est dans <code>docs/SIEM.md</code>.</Empty>;
  return (
    <section><h2>Destinations</h2><ul className="rows">{data.destinations.map((d) => (
      <li key={d.name}><div><strong><span className={`dot ${d.ok ? "online" : "offline"}`} />{d.name}</strong><small>{d.target}</small>{d.last_error && !d.ok && <small className="error-text">{d.last_error}</small>}</div>
        <small>{count(d.sent, "événement envoyé", "événements envoyés")}<br />{number(d.pending)} en attente{d.refused > 0 && `, ${number(d.refused)} refusés`}{d.lost > 0 && `, ${number(d.lost)} perdus`}<br />{d.ok ? `Dernier envoi ${ago(d.last_success)}` : `En panne depuis ${when(d.failing_since)}`}</small></li>))}</ul></section>
  );
}

function UserDialog({ user, self, onClose, onDone }) {
  const [form, setForm] = useState({ username: "", email: "", is_admin: false, password: "", confirm: "", current: "" });
  const field = (key) => ({ value: form[key], onChange: (e) => setForm({ ...form, [key]: e.target.value }) });
  const { run, busy, error } = useAction(async () => {
    if (user) await api.setPassword(user.id, form.password, form.current);
    else await api.addUser({ username: form.username, email: form.email || `${form.username}@local`, is_admin: form.is_admin, password: form.password });
    onDone();
  });
  const ready = form.password.length >= MIN_PASSWORD && form.password === form.confirm && (user ? !self || form.current : form.username);
  return (
    <Dialog title={user ? `Mot de passe de ${user.username}` : "Créer un compte"} onClose={onClose}
      footer={<><button onClick={onClose}>Annuler</button><button className="primary" form="compte" disabled={!ready || busy}>Enregistrer</button></>}>
      <form id="compte" className="stack" onSubmit={(e) => { e.preventDefault(); run(); }}>
        {!user && <><Field label="Nom d'utilisateur"><input autoFocus autoComplete="off" {...field("username")} /></Field>
          <Field label="Adresse électronique (facultatif)"><input type="email" autoComplete="off" {...field("email")} /></Field>
          <label className="check"><input type="checkbox" checked={form.is_admin} onChange={(e) => setForm({ ...form, is_admin: e.target.checked })} /><span>Administrateur<small>Peut ajouter, suspendre et valider. Un lecteur ne peut que consulter.</small></span></label></>}
        {self && <Field label="Mot de passe actuel"><input type="password" autoComplete="current-password" {...field("current")} /></Field>}
        <Field label="Nouveau mot de passe" hint={`${MIN_PASSWORD} caractères au moins.`}><input type="password" autoComplete="new-password" {...field("password")} /></Field>
        <Field label="Confirmation" hint={form.confirm && form.confirm !== form.password ? "Les deux mots de passe diffèrent." : ""}><input type="password" autoComplete="new-password" {...field("confirm")} /></Field>
        {user && <p className="muted">Toutes ses sessions ouvertes seront fermées.</p>}
        {error && <Problem error={error} />}
      </form>
    </Dialog>
  );
}

function Accounts({ user, isAdmin }) {
  const toast = useToast();
  const { data, error, reload } = useLoad(useCallback(() => (isAdmin ? api.users() : Promise.resolve([user])), [isAdmin, user]));
  const [dialog, setDialog] = useState(null);
  const change = useAction(async (id, values) => { await api.updateUser(id, values); reload(); });
  const remove = useAction(async () => { await api.removeUser(dialog.user.id); setDialog(null); reload(); });
  if (!data) return error ? <Problem error={error} retry={reload} /> : <Loading />;
  return (
    <section>
      <header><h2>{isAdmin ? "Comptes" : "Votre compte"}</h2>{isAdmin && <button className="primary" onClick={() => setDialog({ name: "edit" })}><UserPlus size={16} />Créer un compte</button>}</header>
      {change.error && <Problem error={change.error} />}
      <ul className="rows">{data.map((u) => {
        const self = u.id === user.id;
        return (
          <li key={u.id}><div><strong>{u.username}{self && " (vous)"}</strong><small>{u.email}{!u.is_active && ", désactivé"}</small></div>
            <span className="actions">
              {isAdmin && !self && <>
                <select aria-label={`Rôle de ${u.username}`} value={String(u.is_admin)} disabled={change.busy} onChange={(e) => change.run(u.id, { is_admin: e.target.value === "true" })}>
                  <option value="false">Lecteur</option><option value="true">Administrateur</option></select>
                <button disabled={change.busy} onClick={() => change.run(u.id, { is_active: !u.is_active })}>{u.is_active ? "Désactiver" : "Réactiver"}</button></>}
              <button className="icon" aria-label={`Changer le mot de passe de ${u.username}`} title="Mot de passe" onClick={() => setDialog({ name: "edit", user: u })}><KeyRound size={16} /></button>
              {isAdmin && !self && <button className="icon" aria-label={`Supprimer ${u.username}`} title="Supprimer" onClick={() => setDialog({ name: "remove", user: u })}><Trash2 size={16} /></button>}
            </span></li>
        );
      })}</ul>
      {dialog?.name === "edit" && <UserDialog user={dialog.user} self={dialog.user?.id === user.id} onClose={() => setDialog(null)}
        onDone={() => { setDialog(null); toast({ title: dialog.user ? "Mot de passe changé" : "Compte créé" }); reload(); }} />}
      {dialog?.name === "remove" && <Confirm title={`Supprimer ${dialog.user.username} ?`} action="Supprimer" onClose={() => setDialog(null)} onConfirm={remove.run} busy={remove.busy} error={remove.error}>
        <p>Ce compte ne pourra plus se connecter. Ses actions passées restent au journal.</p></Confirm>}
    </section>
  );
}

export default function Settings() {
  useTitle("Réglages");
  const { user, isAdmin } = useSession();
  const [params, setParams] = useSearchParams();
  const tabs = isAdmin ? TABS : TABS.filter(([k]) => ["moteur", "comptes"].includes(k));
  const tab = tabs.some(([k]) => k === params.get("volet")) ? params.get("volet") : "moteur";
  return (
    <>
      <Head title="Réglages">{isAdmin ? "Chaque action faite ici est inscrite au journal." : "Votre compte est en lecture seule."}</Head>
      <div className="page narrow">
        <Segments label="Volet" value={tab} onChange={(v) => setParams({ volet: v }, { replace: true })} options={tabs} />
        {tab === "moteur" && <Engine isAdmin={isAdmin} />}
        {tab === "preuves" && <Proofs />}
        {tab === "export" && <Exports />}
        {tab === "comptes" && <Accounts user={user} isAdmin={isAdmin} />}
      </div>
    </>
  );
}
