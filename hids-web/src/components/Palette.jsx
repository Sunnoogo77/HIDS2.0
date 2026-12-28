import { useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { FileText, Folder, ScrollText } from "lucide-react";
import { useData } from "../context/data";
import { INTEGRITY, PLURAL } from "../lib/labels";
import { Dialog } from "./ui";

/** Recherche rapide : pages, éléments surveillés, journal. */
export default function Palette({ links, onClose }) {
  const { paths } = useData();
  const [text, setText] = useState("");
  const [at, setAt] = useState(0);
  const go = useNavigate();

  const results = useMemo(() => {
    const q = text.trim().toLowerCase();
    const pages = links.filter(([, , label]) => label.toLowerCase().includes(q)).map(([to, Icon, label]) => ({ to, Icon, label }));
    if (!q) return pages;
    const items = paths.filter((p) => p.path.toLowerCase().includes(q)).slice(0, 8).map((p) => ({
      to: `/surveillance/${PLURAL[p.kind]}/${p.id}`, Icon: p.kind === "file" ? FileText : Folder,
      label: p.path, detail: p.host_name ? `${p.host_name}, ${INTEGRITY[p.integrity].toLowerCase()}` : INTEGRITY[p.integrity],
    }));
    const journal = { to: `/journal?contains=${encodeURIComponent(text.trim())}`, Icon: ScrollText, label: `Chercher « ${text.trim()} » dans le journal` };
    return [...items, ...pages, journal];
  }, [text, paths, links]);

  const open = (r) => { onClose(); go(r.to); };
  const onKey = (e) => {
    const step = { ArrowDown: 1, ArrowUp: -1 }[e.key];
    if (step) { e.preventDefault(); setAt((at + step + results.length) % results.length); }
    if (e.key === "Enter" && results[at]) { e.preventDefault(); open(results[at]); }
  };

  return (
    <Dialog title="Rechercher" onClose={onClose}>
      <input
        autoFocus type="search" aria-label="Rechercher" placeholder="Un chemin, une page…" value={text}
        onChange={(e) => { setText(e.target.value); setAt(0); }} onKeyDown={onKey}
      />
      <ul className="palette">
        {results.map((r, i) => (
          <li key={r.to + r.label}>
            <button className={i === at ? "ghost current" : "ghost"} onMouseEnter={() => setAt(i)} onClick={() => open(r)}>
              <r.Icon size={16} /><span>{r.label}</span>{r.detail && <small>{r.detail}</small>}
            </button>
          </li>
        ))}
      </ul>
    </Dialog>
  );
}
