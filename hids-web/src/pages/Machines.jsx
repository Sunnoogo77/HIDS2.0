import { useCallback, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Check, Copy, Pencil, Plus, RotateCcw, Server, Unplug } from "lucide-react";
import Print from "../components/Print";
import { Confirm, Dialog, Field, Head, Loading, Problem } from "../components/ui";
import { useData } from "../context/data";
import { useSession } from "../context/session";
import { api } from "../lib/api";
import { ago, count, number, when } from "../lib/format";
import { useAction, useLoad, useTitle } from "../lib/hooks";
import { HOST_STATUS } from "../lib/labels";
import { sha256 } from "../lib/sha256";

const none = async () => [];

function CopyButton({ text }) {
  const [done, setDone] = useState(false);
  // Le presse-papiers n'est accessible qu'en HTTPS ou sur localhost ; le texte reste sélectionnable.
  if (!navigator.clipboard) return null;
  return <button onClick={async () => { await navigator.clipboard.writeText(text); setDone(true); }}>{done ? <Check size={16} /> : <Copy size={16} />}{done ? "Copié" : "Copier"}</button>;
}

function Enroll({ host, onClose, onDone }) {
  const [name, setName] = useState(host?.name || "");
  const [made, setMade] = useState(null);
  const { run, busy, error } = useAction(async () => { setMade(await api.enrollHost(name.trim(), host?.id)); onDone(); });
  return (
    <Dialog title={host ? `Réinstaller l'agent de ${host.name}` : "Ajouter une machine"} onClose={onClose} wide footer={made ? <button className="primary" onClick={onClose}>Terminé</button>
      : <><button onClick={onClose}>Annuler</button><button className="primary" form="enroler" disabled={busy}>Créer l'invitation</button></>}>
      {made ? (
        <div className="stack">
          <p>Lancez cette commande sur la machine à surveiller. Elle contient un jeton à usage unique, qui ne sera plus affiché et expire le {when(made.expires_at)}.</p>
          <pre className="command">{made.command}</pre>
          <CopyButton text={made.command} />
          <small>Certificat interne ? Copiez l'autorité sur la machine, puis ajoutez <code>--cacert root.crt</code> à <code>curl</code> et <code>--ca-file root.crt</code> à la commande <code>install</code>.</small>
          {made.sha256 && <Field label="Empreinte SHA-256 de l'agent, à comparer avant de l'exécuter"><code className="hash">{made.sha256}</code></Field>}
        </div>
      ) : (
        <form id="enroler" className="stack" onSubmit={(e) => { e.preventDefault(); run(); }}>
          <p>{host ? "Ses références et son historique sont conservés. L'ancien agent ne pourra plus se connecter." : "Un petit programme, l'agent, relève les empreintes sur la machine et les envoie ici. Un attaquant qui prend cette machine ne peut donc pas effacer ce qui a déjà été reçu."}</p>
          {!host && <Field label="Nom de la machine (facultatif)" hint="À défaut, l'agent donne le nom de la machine."><input autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="srv-web-02" /></Field>}
          {error && <Problem error={error} />}
        </form>
      )}
    </Dialog>
  );
}

function Rename({ host, onClose, onDone }) {
  const [name, setName] = useState(host.name);
  const { run, busy, error } = useAction(async () => { await api.renameHost(host.id, name.trim()); onDone(); onClose(); });
  return (
    <Dialog title="Renommer la machine" onClose={onClose} footer={<><button onClick={onClose}>Annuler</button><button className="primary" form="renommer" disabled={busy || !name.trim()}>Renommer</button></>}>
      <form id="renommer" className="stack" onSubmit={(e) => { e.preventDefault(); run(); }}>
        <Field label="Nom"><input autoFocus value={name} onChange={(e) => setName(e.target.value)} /></Field>{error && <Problem error={error} />}</form>
    </Dialog>
  );
}

function Machine({ host, isAdmin, onOpen, onAct }) {
  const { counts } = host;
  const altered = counts.changed + counts.missing;
  // Sans relevé, rien ne prouve que les fichiers sont encore conformes.
  const blind = { offline: "État inconnu", revoked: "Plus surveillée" }[host.status];
  const remarks = [
    host.gaps > 0 && `${count(host.gaps, "relevé perdu", "relevés perdus")}`,
    host.pending > 0 && `${count(host.pending, "relevé en attente", "relevés en attente")}`,
    host.outdated && "Agent à mettre à jour",
    Math.abs(host.clock_skew || 0) > 60 && `Horloge décalée de ${count(Math.round(Math.abs(host.clock_skew) / 60), "minute")}`,
    counts.error > 0 && `${count(counts.error, "élément non vérifié", "éléments non vérifiés")}`,
  ].filter(Boolean);
  return (
    <li className={`machine ${altered ? "altered" : ""} ${host.status}`}>
      <button className="machine-main" onClick={() => onOpen(host)}>
        <Print hash={sha256(host.id)} size={58} />
        <div>
          <h2>{host.name}</h2>
          <p><span className={`dot ${host.status}`} />{host.local ? "Ce serveur" : HOST_STATUS[host.status] || host.status}{!host.local && host.status !== "online" && host.last_seen && `, vue ${ago(host.last_seen)}`}</p>
        </div>
        <p className="machine-state"><b>{altered ? count(altered, "altération") : blind || (counts.files + counts.folders ? "Conforme" : "Rien à surveiller")}</b>
          {count(counts.files, "fichier")}, {count(counts.folders, "dossier")}, {count(host.alerts_24h, "alerte")} en 24 h</p>
      </button>
      {(!host.local || host.os || remarks.length > 0) && <footer>
        <small>{[host.os, host.address, host.agent_version && `v${host.agent_version}`].filter(Boolean).join(", ")}</small>
        {remarks.map((r) => <small key={r} className="remark">{r}</small>)}
        {isAdmin && !host.local && <span className="row-actions">
          <button className="ghost icon" aria-label={`Renommer ${host.name}`} title="Renommer" onClick={() => onAct("rename", host)}><Pencil size={16} /></button>
          <button className="ghost icon" aria-label={`Réinstaller l'agent de ${host.name}`} title="Réinstaller l'agent" onClick={() => onAct("enroll", host)}><RotateCcw size={16} /></button>
          {host.status !== "revoked" && <button className="ghost icon" aria-label={`Révoquer ${host.name}`} title="Révoquer" onClick={() => onAct("revoke", host)}><Unplug size={16} /></button>}
        </span>}
      </footer>}
    </li>
  );
}

export default function Machines() {
  useTitle("Machines");
  const { hosts, paths, alerts, health, loaded, reload, setHost } = useData();
  const { isAdmin } = useSession();
  const go = useNavigate();
  const [dialog, setDialog] = useState(null);
  const agents = hosts !== null;
  const invitations = useLoad(useCallback(() => (agents && isAdmin ? api.enrollments() : none()), [agents, isAdmin]), 15_000);
  const revoke = useAction(async () => { await api.revokeHost(dialog.host.id); setDialog(null); reload(); });
  const cancel = useAction(async (id) => { await api.cancelEnrollment(id); invitations.reload(); });
  if (!loaded) return <Loading />;

  const of = (test) => paths.filter(test).length;
  const local = {
    id: health.host_id, name: health.host_name, local: true, status: "online", last_seen: health.heartbeat, gaps: 0,
    alerts_24h: alerts.filter((e) => Date.now() - new Date(e.time) < 86400e3).length,
    counts: {
      files: of((p) => p.kind === "file"), folders: of((p) => p.kind === "folder"), changed: of((p) => p.integrity === "changed"),
      missing: of((p) => p.integrity === "missing"), error: of((p) => p.integrity === "error"),
    },
  };
  const list = hosts || [local];
  const close = () => setDialog(null);
  const done = () => { reload(); invitations.reload(); };
  return (
    <>
      <Head title="Machines" actions={isAdmin && agents && <button className="inverse" onClick={() => setDialog({ name: "enroll" })}><Plus size={18} />Ajouter une machine</button>}>
        {count(list.filter((h) => h.status !== "revoked").length, "machine surveillée", "machines surveillées")}{agents && list.length > 1 && `, ${number(list.filter((h) => h.status === "online").length)} en ligne`}
      </Head>
      <div className="page">
        <ul className="machines">
          {list.map((h) => <Machine key={h.id} host={h} isAdmin={isAdmin} onAct={(name, host) => setDialog({ name, host })}
            onOpen={() => { if (agents) setHost(h.id); go("/surveillance"); }} />)}
        </ul>
        {!agents && <div className="note"><Server size={18} /><p>Ce serveur ne surveille que lui-même. Les agents, pour surveiller d'autres machines, ne sont pas disponibles dans cette version.</p></div>}
        {invitations.data?.length > 0 && (
          <section><h2>Invitations en attente</h2>
            <ul className="rows">{invitations.data.map((i) => <li key={i.id}><div><strong>{i.name || "Machine sans nom"}</strong><small>Expire le {when(i.expires_at)}</small></div>
              <button disabled={cancel.busy} onClick={() => cancel.run(i.id)}>Annuler</button></li>)}</ul></section>
        )}
        {cancel.error && <Problem error={cancel.error} />}
      </div>
      {dialog?.name === "enroll" && <Enroll host={dialog.host} onClose={close} onDone={done} />}
      {dialog?.name === "rename" && <Rename host={dialog.host} onClose={close} onDone={done} />}
      {dialog?.name === "revoke" && <Confirm title={`Révoquer ${dialog.host.name} ?`} action="Révoquer" onClose={close} onConfirm={revoke.run} busy={revoke.busy} error={revoke.error}>
        <p>Son agent ne pourra plus rien envoyer. L'historique et les références de la machine sont conservés.</p></Confirm>}
    </>
  );
}
