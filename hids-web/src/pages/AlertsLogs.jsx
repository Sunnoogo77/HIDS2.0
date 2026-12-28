import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useAuth } from "../context/AuthProvider";

const PAGE_SIZE = 15;
const REFRESH_MS = 4000;
const LEVELS = { alerts: ["critical", "high", "medium"], activity: ["low", "info"] };

const TONES = {
  critical: "bg-red-500/30 text-white",
  high: "bg-red-500/20 text-red-300",
  medium: "bg-yellow-500/20 text-yellow-300",
  low: "bg-sky-500/20 text-sky-300",
  info: "bg-green-500/20 text-green-300",
};

export default function AlertsLogs() {
  const { token } = useAuth();
  const [tab, setTab] = useState("alerts");
  const [page, setPage] = useState(1);
  const [severity, setSeverity] = useState("");
  const [contains, setContains] = useState("");
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  const switchTo = (next) => { setTab(next); setPage(1); setSeverity(""); setContains(""); };

  useEffect(() => {
    let stopped = false;
    const load = async () => {
      try {
        const r = await api.events(token, { alerts: tab === "alerts", page, limit: PAGE_SIZE, severity, contains });
        if (!stopped) { setData(r); setError(""); }
      } catch (e) {
        if (!stopped) setError(e.message);
      }
    };
    load();
    const id = setInterval(load, REFRESH_MS);
    return () => { stopped = true; clearInterval(id); };
  }, [token, tab, page, severity, contains]);

  const pageCount = data?.page_count || 1;

  return (
    <div className="space-y-6">
      <div className="flex gap-2">
        {["alerts", "activity"].map((t) => (
          <button
            key={t}
            onClick={() => switchTo(t)}
            className={`px-3 py-1.5 rounded-md border capitalize ${tab === t ? "bg-panel2 border-white/10" : "bg-panel/50 border-white/5"}`}
          >{t}</button>
        ))}
      </div>

      <div className="card p-3 flex flex-wrap gap-3">
        <select
          className="bg-panel2 border border-white/10 rounded-md text-sm px-2 py-1"
          value={severity}
          onChange={(e) => { setSeverity(e.target.value); setPage(1); }}
        >
          <option value="">Severity: any</option>
          {LEVELS[tab].map((l) => <option key={l} value={l}>{l}</option>)}
        </select>
        <input
          className="bg-panel2 border border-white/10 rounded-md text-sm px-2 py-1"
          placeholder="Search…"
          value={contains}
          onChange={(e) => { setContains(e.target.value); setPage(1); }}
        />
      </div>

      {error && <div className="rounded-md bg-red-500/20 px-3 py-2 text-sm text-red-300">{error}</div>}

      <div className="card p-0 overflow-hidden">
        <table className="w-full text-sm">
          <thead className="bg-white/5 text-muted text-left">
            <tr>{["Date", "Severity", "Source", "Message"].map((h) => <th key={h} className="px-4 py-3">{h}</th>)}</tr>
          </thead>
          <tbody>
            {!data && <tr><td colSpan={4} className="px-4 py-6 text-muted">Loading…</td></tr>}
            {data?.items.length === 0 && <tr><td colSpan={4} className="px-4 py-6 text-muted">No events</td></tr>}
            {data?.items.map((e) => (
              <tr key={e.id} className="border-t border-white/5">
                <td className="px-4 py-2 text-muted whitespace-nowrap">{new Date(e.time).toLocaleString()}</td>
                <td className="px-4 py-2"><span className={`px-2 py-1 rounded-full text-xs font-bold ${TONES[e.severity]}`}>{e.severity}</span></td>
                <td className="px-4 py-2">{e.category}</td>
                <td className="px-4 py-2 break-all">{e.message}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="flex items-center justify-between text-xs text-muted">
        <span>Page {Math.min(page, pageCount)} / {pageCount}</span>
        <div className="flex gap-2">
          <button className="btn disabled:opacity-50" onClick={() => setPage(page - 1)} disabled={page <= 1}>← Prev</button>
          <button className="btn disabled:opacity-50" onClick={() => setPage(page + 1)} disabled={page >= pageCount}>Next →</button>
        </div>
      </div>
    </div>
  );
}
