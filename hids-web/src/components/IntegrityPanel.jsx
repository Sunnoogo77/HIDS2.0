import { useCallback, useEffect, useState } from "react";
import { api } from "../lib/api";
import Modal from "./Modal";

const short = (hash) => (hash ? `${hash.slice(0, 16)}…` : "—");
const when = (iso) => (iso ? new Date(iso).toLocaleString() : "—");

const CHANGE_TONE = {
  added: "text-emerald-300",
  removed: "text-red-300",
  modified: "text-amber-300",
  moved: "text-sky-300",
};

/** Détail d'un élément : ce qui a changé, et toutes ses références depuis la première. */
export default function IntegrityPanel({ token, kind, item, isAdmin, onClose, onChanged }) {
  const [diff, setDiff] = useState(null);
  const [history, setHistory] = useState(null);
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  const load = useCallback(async () => {
    try {
      const [d, h] = await Promise.all([api.changes(token, kind, item.id), api.history(token, kind, item.id)]);
      setDiff(d);
      setHistory(h);
    } catch (e) {
      setError(e.message);
    }
  }, [token, kind, item.id]);

  useEffect(() => { load(); }, [load]);

  const accept = async () => {
    setSaving(true);
    setError("");
    try {
      // La signature désigne l'état affiché ici : s'il a bougé depuis, le serveur refuse.
      await api.accept(token, kind, item.id, { signature: diff.signature, reason });
      setReason("");
      await load();
      onChanged();
    } catch (e) {
      setError(e.message);
    } finally {
      setSaving(false);
    }
  };

  const canAccept = isAdmin && diff?.changes_total > 0;

  return (
    <Modal
      open
      title={item.path}
      onClose={onClose}
      actions={<button className="btn" onClick={onClose}>Close</button>}
    >
      <div className="space-y-5 max-h-[65vh] overflow-auto soft-scroll pr-2">
        {error && <div className="rounded-md bg-red-500/20 px-3 py-2 text-red-300">{error}</div>}
        {item.last_error && <div className="rounded-md bg-red-500/20 px-3 py-2 text-red-300">{item.last_error}</div>}

        {diff?.sensitive && (
          <div className="rounded-md bg-sky-500/10 px-3 py-2">
            <div className="text-white">{diff.sensitive.title}</div>
            <div>{diff.sensitive.why}</div>
            <div className="mt-1 text-xs text-muted">
              MITRE ATT&amp;CK: {diff.sensitive.techniques.map((t) => `${t.id} ${t.name}`).join(" · ")}
            </div>
          </div>
        )}

        <section>
          <h4 className="mb-2 text-white">Changes since the current reference ({diff?.changes_total ?? "…"})</h4>
          {diff?.changes_total === 0 && <div className="text-muted">None.</div>}
          <ul className="space-y-1">
            {diff?.changes.map((c) => (
              <li key={c.path} className="font-mono text-xs break-all">
                <span className={CHANGE_TONE[c.change]}>{c.change}</span> {c.path === "." ? item.path : c.path}
                {c.fields.length > 0 && <span className="text-muted"> ({c.fields.join(", ")})</span>}
              </li>
            ))}
          </ul>
          {canAccept && (
            <div className="mt-3 space-y-2">
              <input
                className="input w-full"
                placeholder="Why is this change legitimate?"
                value={reason}
                onChange={(e) => setReason(e.target.value)}
              />
              <button className="btn disabled:opacity-50" disabled={reason.trim().length < 3 || saving} onClick={accept}>
                Accept as the new reference
              </button>
            </div>
          )}
        </section>

        <section>
          <h4 className="mb-2 text-white">References</h4>
          <ul className="space-y-2">
            {history?.references.map((r) => (
              <li key={r.version} className="border-l-2 border-white/10 pl-3">
                <div>
                  <span className="text-white">v{r.version}</span>{" "}
                  {r.version === 1 && <span className="badge text-emerald-300">original</span>}{" "}
                  <span className="font-mono text-xs" title={r.hash}>{short(r.hash)}</span>
                </div>
                <div className="text-xs text-muted">
                  {when(r.created_at)} · {r.created_by}{r.reason ? ` · ${r.reason}` : ""}
                </div>
              </li>
            ))}
          </ul>
        </section>

        <section>
          <h4 className="mb-2 text-white">History</h4>
          <ul className="space-y-1">
            {history?.events.map((e) => (
              <li key={e.id} className="text-xs">
                <span className="text-muted">{when(e.time)}</span> {e.message}
              </li>
            ))}
          </ul>
        </section>
      </div>
    </Modal>
  );
}
