import { useEffect, useState } from "react";
import { NavLink, useLocation } from "react-router-dom";
import {
  BookOpen, FileText, Fingerprint, LogOut, Menu, Moon, Network, ScrollText, Search, Server, Settings, ShieldCheck, Sun, X,
} from "lucide-react";
import { useData } from "../context/data";
import { useSession } from "../context/session";
import { needsReview } from "../lib/labels";
import Palette from "./Palette";
import Print from "./Print";
import { Problem } from "./ui";

const LOGO = "5d41402abc4b2a76b9719d911017c5925d41402abc4b2a76b9719d911017c592";
const LINKS = [
  ["/", Fingerprint, "Vue d'ensemble"], ["/surveillance", ShieldCheck, "Surveillance"], ["/journal", ScrollText, "Journal"],
  ["/machines", Server, "Machines"], ["/connexions", Network, "Connexions réseau"], ["/apprendre", BookOpen, "Comprendre"],
  ["/rapport", FileText, "Rapport"], ["/reglages", Settings, "Réglages"],
];

function ThemeButton() {
  const system = () => (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light");
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme || system());
  const other = theme === "dark" ? "light" : "dark";
  const change = () => {
    document.documentElement.dataset.theme = other;
    localStorage.setItem("hids.theme", other);
    setTheme(other);
  };
  const Icon = theme === "dark" ? Sun : Moon;
  return <button className="icon" onClick={change} aria-label={theme === "dark" ? "Thème clair" : "Thème sombre"}><Icon size={18} /></button>;
}

export default function Shell({ children }) {
  const { user, signOut } = useSession();
  const { paths, hosts, host, setHost, error, reload } = useData();
  const [open, setOpen] = useState(false);
  const [searching, setSearching] = useState(false);
  const { pathname } = useLocation();
  const review = paths.filter(needsReview).length;

  useEffect(() => { setOpen(false); setSearching(false); scrollTo(0, 0); }, [pathname]);
  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setSearching((s) => !s); }
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="shell">
      <a className="skip" href="#contenu">Aller au contenu</a>
      <aside className={open ? "rail open" : "rail"}>
        <div className="brand">
          <Print hash={LOGO} size={30} /><strong>HIDS</strong>
          <button className="icon only-small" aria-label={open ? "Fermer le menu" : "Ouvrir le menu"} aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? <X size={22} /> : <Menu size={22} />}
          </button>
        </div>
        <div className="rail-body">
          <button className="search" onClick={() => setSearching(true)}><Search size={16} />Rechercher<kbd>Ctrl K</kbd></button>
          {hosts?.length > 1 && (
            <select aria-label="Machine affichée" value={host} onChange={(e) => setHost(e.target.value)}>
              <option value="">Toutes les machines</option>
              {hosts.map((h) => <option key={h.id} value={h.id}>{h.name}</option>)}
            </select>
          )}
          <nav aria-label="Navigation principale">
            {LINKS.map(([to, Glyph, label]) => (
              <NavLink key={to} to={to} end={to === "/"}>
                <Glyph size={18} />{label}
                {to === "/surveillance" && review > 0 && <b aria-label={`${review} à examiner`}>{review}</b>}
              </NavLink>
            ))}
          </nav>
          <div className="account">
            <div><strong>{user.username}</strong><small>{user.is_admin ? "Administrateur" : "Lecteur"}</small></div>
            <ThemeButton />
            <button className="icon" aria-label="Se déconnecter" onClick={signOut}><LogOut size={18} /></button>
          </div>
        </div>
      </aside>
      <main id="contenu">
        {error && <div className="outage"><Problem error={`${error.message} Les données affichées peuvent être anciennes.`} retry={reload} /></div>}
        {children}
      </main>
      {searching && <Palette links={LINKS} onClose={() => setSearching(false)} />}
    </div>
  );
}
