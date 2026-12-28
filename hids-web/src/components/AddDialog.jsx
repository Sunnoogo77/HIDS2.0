import { useState } from "react";
import { CornerLeftUp, FileText, Folder, Lightbulb } from "lucide-react";
import { useData } from "../context/data";
import { useToast } from "../context/toast";
import { api } from "../lib/api";
import { ESSENTIALS, explain } from "../lib/catalog";
import { count } from "../lib/format";
import { useAction } from "../lib/hooks";
import { FREQUENCY, PLURAL } from "../lib/labels";
import { Dialog, Field, Problem, Segments } from "./ui";

/** Les gestionnaires de fichiers entourent parfois de guillemets un chemin copié. */
const clean = (raw) => raw.trim().replace(/^(["'])(.*)\1$/, "$2");

function Browser({ start, kind, onPick }) {
  const [listing, setListing] = useState(null);
  const { run, busy, error } = useAction(async (path) => setListing(await api.browse(path)));
  if (!listing) {
    return (
      <>
        <button type="button" disabled={busy} onClick={() => run(start.startsWith("/") ? start : "/etc")}><Folder size={16} />Parcourir le serveur</button>
        {error && <p className="hint">{error === "Path not allowed or FS allowlist not configured"
          ? "Ce dossier n'est pas ouvert à la navigation (réglage FS_ALLOWLIST du serveur). Vous pouvez toujours saisir le chemin."
          : error}</p>}
      </>
    );
  }
  const parent = listing.cwd.replace(/\/[^/]+$/, "") || "/";
  return (
    <div className="browser">
      <div><button type="button" className="ghost" onClick={() => run(parent)}><CornerLeftUp size={16} /></button><code>{listing.cwd}</code>
        {kind === "folder" && <button type="button" onClick={() => onPick(listing.cwd)}>Choisir ce dossier</button>}</div>
      {error && <p className="hint">{error}</p>}
      <ul>
        {listing.items.filter((i) => kind === "file" || i.type === "dir").map((i) => (
          <li key={i.path}><button type="button" className="ghost" onClick={() => (i.type === "dir" ? run(i.path) : onPick(i.path))}>
            {i.type === "dir" ? <Folder size={16} /> : <FileText size={16} />}{i.name}</button></li>
        ))}
      </ul>
    </div>
  );
}

function HostField({ value, onChange }) {
  const hosts = useData().hosts?.filter((h) => h.status !== "revoked") || [];
  if (hosts.length < 2) return null;
  return (
    <Field label="Machine">
      <select value={value} onChange={(e) => onChange(e.target.value)}>
        {hosts.map((h) => <option key={h.id} value={h.local ? "" : h.id}>{h.name}{h.local ? " (ce serveur)" : ""}</option>)}
      </select>
    </Field>
  );
}

const useHostChoice = () => {
  const { host, hosts } = useData();
  return useState(hosts?.find((h) => h.id === host)?.local ? "" : host);
};

export function AddDialog({ onClose, initial = {} }) {
  const { catalog, reload } = useData();
  const toast = useToast();
  const [kind, setKind] = useState(initial.kind || "file");
  const [target, setTarget] = useState(initial.path || "");
  const [label, setLabel] = useState("");
  const [frequency, setFrequency] = useState("hourly");
  const [host, setHost] = useHostChoice();
  const why = kind !== "ip" && target && explain(catalog, clean(target));

  const { run, busy, error } = useAction(async () => {
    const value = clean(target);
    await api.add(PLURAL[kind], kind === "ip" ? { ip: value, hostname: label || null, frequency }
      : { path: value, frequency, ...(host && { host_id: host }) });
    toast({ title: "Surveillance ajoutée", text: value });
    reload();
    onClose();
  });

  return (
    <Dialog
      title="Surveiller un élément" onClose={onClose}
      footer={<><button onClick={onClose}>Annuler</button><button className="primary" form="ajout" disabled={busy || !target.trim()}>Surveiller</button></>}
    >
      <form id="ajout" className="stack" onSubmit={(e) => { e.preventDefault(); run(); }}>
        <Segments label="Type d'élément" value={kind} onChange={setKind} options={[["file", "Fichier"], ["folder", "Dossier"], ["ip", "Adresse IP"]]} />
        {kind !== "ip" && <HostField value={host} onChange={setHost} />}
        <Field label={kind === "ip" ? "Adresse" : "Chemin absolu sur la machine"}>
          <input autoFocus className="mono" value={target} onChange={(e) => setTarget(e.target.value)} spellCheck="false"
            placeholder={{ file: "/etc/ssh/sshd_config", folder: "/etc/ssh", ip: "192.168.1.10" }[kind]} />
        </Field>
        {kind !== "ip" && !host && <Browser key={kind} start={clean(target)} kind={kind} onPick={setTarget} />}
        {why && <div className="note"><Lightbulb size={18} /><p><strong>{why.title}.</strong> {why.why}</p></div>}
        {kind === "ip" && <Field label="Nom (facultatif)"><input value={label} onChange={(e) => setLabel(e.target.value)} placeholder="Imprimante du 2e étage" /></Field>}
        <Field label="Fréquence de contrôle"><select value={frequency} onChange={(e) => setFrequency(e.target.value)}>
          {Object.entries(FREQUENCY).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></Field>
        {error && <Problem error={error} />}
      </form>
    </Dialog>
  );
}

export function EssentialsDialog({ onClose }) {
  const { catalog, paths, hosts, reload } = useData();
  const toast = useToast();
  const [host, setHost] = useHostChoice();
  const [skipped, setSkipped] = useState(new Set());
  const [refused, setRefused] = useState([]);
  const localId = hosts?.find((h) => h.local)?.id;
  const known = new Set(paths.filter((p) => !p.host_id || p.host_id === (host || localId)).map((p) => p.path));
  const left = ESSENTIALS.filter((e) => !known.has(e.path));
  const chosen = left.filter((e) => !skipped.has(e.path));

  const { run, busy } = useAction(async () => {
    const problems = [];
    for (const { kind, path } of chosen) {
      try {
        await api.add(PLURAL[kind], { path, frequency: "hourly", ...(host && { host_id: host }) });
      } catch (e) {
        problems.push(`${path} : ${e.message}`);
      }
    }
    reload();
    setRefused(problems);
    if (chosen.length > problems.length) toast({ title: `${count(chosen.length - problems.length, "élément ajouté", "éléments ajoutés")}` });
    if (!problems.length) onClose();
  });
  const toggle = (path) => setSkipped((s) => { const n = new Set(s); if (!n.delete(path)) n.add(path); return n; });

  return (
    <Dialog
      title="Surveiller l'essentiel" onClose={onClose} wide
      footer={<><button onClick={onClose}>Annuler</button><button className="primary" disabled={busy || !chosen.length} onClick={run}>
        {busy ? "Ajout en cours…" : `Surveiller ${count(chosen.length, "élément")}`}</button></>}
    >
      <p>Les chemins que les attaquants modifient le plus souvent sur un serveur Linux, contrôlés chaque heure. Un fichier absent est surveillé aussi : son apparition déclenchera une alerte.</p>
      <HostField value={host} onChange={setHost} />
      {!left.length && <p><strong>Tout est déjà surveillé.</strong></p>}
      <ul className="checks">
        {left.map(({ path }) => (
          <li key={path}><label><input type="checkbox" checked={!skipped.has(path)} onChange={() => toggle(path)} />
            <span><code>{path}</code><small>{explain(catalog, path)?.why}</small></span></label></li>
        ))}
      </ul>
      {refused.map((r) => <Problem key={r} error={r} />)}
    </Dialog>
  );
}
