import { useEffect, useId, useRef } from "react";
import {
  AlertOctagon, AlertTriangle, Check, CircleDashed, CircleSlash, FileX2, Info, PencilLine, ShieldAlert, X,
} from "lucide-react";
import { INTEGRITY, SEVERITY } from "../lib/labels";

const SEVERITY_ICON = { critical: AlertOctagon, high: ShieldAlert, medium: AlertTriangle, low: Info, info: Info };
const INTEGRITY_ICON = { ok: Check, changed: PencilLine, missing: FileX2, error: CircleSlash, pending: CircleDashed };

export function Severity({ level }) {
  const Icon = SEVERITY_ICON[level] || Info;
  return <span className={`tag sev-${level}`}><Icon size={14} />{SEVERITY[level] || level}</span>;
}

export function Integrity({ state }) {
  const Icon = INTEGRITY_ICON[state] || CircleDashed;
  return <span className={`tag int-${state}`}><Icon size={14} />{INTEGRITY[state] || state}</span>;
}

/** Bandeau de titre, dans la couleur de l'encre. */
export function Head({ title, children, actions }) {
  return (
    <header className="head">
      <div><h1>{title}</h1>{children && <p>{children}</p>}</div>
      {actions && <div className="actions">{actions}</div>}
    </header>
  );
}

export function Loading() {
  return <div className="loading" role="status"><span className="pulse" />Chargement…</div>;
}

export function Problem({ error, retry }) {
  return (
    <div className="note bad" role="alert">
      <ShieldAlert size={18} /><p>{typeof error === "string" ? error : error.message}</p>
      {retry && <button onClick={retry}>Réessayer</button>}
    </div>
  );
}

export function Empty({ title, children, action }) {
  return <div className="empty"><h3>{title}</h3>{children && <p>{children}</p>}{action}</div>;
}

export function Field({ label, hint, children }) {
  return <label className="field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>;
}

export function Segments({ value, onChange, options, label }) {
  return (
    <div className="segments" role="group" aria-label={label}>
      {options.map(([key, text]) => (
        <button key={key} type="button" aria-pressed={key === value} onClick={() => onChange(key)}>{text}</button>
      ))}
    </div>
  );
}

export function Pager({ page, pages, onChange }) {
  if (pages <= 1) return null;
  return (
    <nav className="pager" aria-label="Pages">
      <button disabled={page <= 1} onClick={() => onChange(page - 1)}>Précédent</button>
      <span>Page {page} sur {pages}</span>
      <button disabled={page >= pages} onClick={() => onChange(page + 1)}>Suivant</button>
    </nav>
  );
}

export function Dialog({ title, onClose, children, footer, wide }) {
  const ref = useRef(null);
  const id = useId();
  useEffect(() => {
    const dialog = ref.current;
    dialog.showModal();
    return () => dialog.close();
  }, []);
  return (
    <dialog
      ref={ref} aria-labelledby={id} className={wide ? "wide" : ""}
      onCancel={(e) => { e.preventDefault(); onClose(); }}
      onMouseDown={(e) => { if (e.target === ref.current) onClose(); }}
    >
      <div className="dialog">
        <header><h2 id={id}>{title}</h2><button className="ghost icon" aria-label="Fermer" onClick={onClose}><X size={20} /></button></header>
        <div className="dialog-body">{children}</div>
        {footer && <footer>{footer}</footer>}
      </div>
    </dialog>
  );
}

export function Confirm({ title, children, action, onConfirm, onClose, busy, error }) {
  return (
    <Dialog
      title={title} onClose={onClose}
      footer={<><button onClick={onClose}>Annuler</button><button className="danger" disabled={busy} onClick={onConfirm}>{action}</button></>}
    >
      {children}
      {error && <Problem error={error} />}
    </Dialog>
  );
}
