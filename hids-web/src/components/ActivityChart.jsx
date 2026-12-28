import { useEffect, useMemo, useRef, useState } from "react";
import { count, dayKey, dayLabel, longDay, number } from "../lib/format";
import { SEVERITY } from "../lib/labels";

const HEIGHT = 260, BOTTOM = 24, TOP = 12, LEFT = 34;
const ALERTS = ["medium", "high", "critical"];

function perDay(items, days) {
  const buckets = new Map();
  for (let i = days - 1; i >= 0; i--) {
    const date = new Date();
    date.setHours(12, 0, 0, 0);
    date.setDate(date.getDate() - i);
    buckets.set(dayKey(date), { date, medium: 0, high: 0, critical: 0, other: 0, alerts: 0 });
  }
  for (const { hour, severity, count: n } of items) {
    const bucket = buckets.get(dayKey(hour));
    if (!bucket) continue;
    if (ALERTS.includes(severity)) { bucket[severity] += n; bucket.alerts += n; } else bucket.other += n;
  }
  return [...buckets.values()];
}

function ceiling(value) {
  const power = 10 ** Math.floor(Math.log10(Math.max(1, value)));
  return Math.max(4, [1, 2, 4, 6, 8, 10].map((n) => n * power).find((n) => n >= value));
}

/** Alertes par jour, empilées par gravité. */
export default function ActivityChart({ items, days }) {
  const box = useRef(null);
  const [width, setWidth] = useState(640);
  const [hover, setHover] = useState(null);
  const [table, setTable] = useState(false);
  useEffect(() => {
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(box.current);
    return () => observer.disconnect();
  }, []);

  const data = useMemo(() => perDay(items, days), [items, days]);
  const max = ceiling(Math.max(...data.map((d) => d.alerts)));
  const step = (width - LEFT) / data.length;
  const bar = Math.min(28, step * 0.62);
  const y = (n) => HEIGHT - BOTTOM - (n / max) * (HEIGHT - BOTTOM - TOP);
  const every = Math.ceil(data.length / Math.max(2, Math.floor(width / 90)));
  const shown = hover === null ? null : data[hover];

  return (
    <figure className="chart">
      <div className="legend">
        {[...ALERTS].reverse().map((s) => <span key={s}><i className={`fill-${s}`} />{SEVERITY[s]}</span>)}
        <button className="link" onClick={() => setTable(!table)}>{table ? "Voir le graphique" : "Voir le tableau"}</button>
      </div>
      <div ref={box} className="chart-box" onPointerLeave={() => setHover(null)}>
        {table ? (
          <table className="compact">
            <thead><tr><th>Jour</th><th>Critiques</th><th>Élevées</th><th>Moyennes</th></tr></thead>
            <tbody>{data.map((d) => <tr key={+d.date}><td>{dayLabel(d.date)}</td><td>{d.critical}</td><td>{d.high}</td><td>{d.medium}</td></tr>)}</tbody>
          </table>
        ) : (
          <svg width={width} height={HEIGHT} role="img" aria-label={`Alertes par jour sur ${days} jours, ${number(data.reduce((n, d) => n + d.alerts, 0))} au total`}>
            {[0, max / 2, max].map((n) => (
              <g key={n}><line x1={LEFT} x2={width} y1={y(n)} y2={y(n)} className="grid" /><text x={LEFT - 8} y={y(n) + 4} textAnchor="end">{number(n)}</text></g>
            ))}
            {data.map((d, i) => {
              const x = LEFT + i * step + (step - bar) / 2;
              let base = 0;
              const parts = ALERTS.filter((s) => d[s]);
              return (
                <g key={+d.date} className={hover !== null && hover !== i ? "dim" : ""}>
                  {parts.map((s, k) => {
                    const from = y(base), to = y(base += d[s]);
                    const top = k === parts.length - 1, h = Math.max(1, from - to - (k ? 2 : 0));
                    const r = top ? Math.min(4, h, bar / 2) : 0;
                    return <path key={s} className={`fill-${s}`} d={`M${x},${to + h}V${to + r}q0,${-r} ${r},${-r}H${x + bar - r}q${r},0 ${r},${r}V${to + h}Z`} />;
                  })}
                  {(data.length - 1 - i) % every === 0 && <text x={x + bar / 2} y={HEIGHT - 6} textAnchor={i === data.length - 1 ? "end" : "middle"} dx={i === data.length - 1 ? bar / 2 : 0}>{dayLabel(d.date)}</text>}
                  <rect x={LEFT + i * step} y="0" width={step} height={HEIGHT - BOTTOM} fill="transparent" onPointerEnter={() => setHover(i)} />
                </g>
              );
            })}
          </svg>
        )}
        {shown && !table && (
          <div className="tip" style={{ left: Math.min(width - 190, Math.max(0, LEFT + hover * step + step / 2 - 95)) }}>
            <strong>{longDay(shown.date)}</strong>
            {shown.alerts === 0 && <span>Aucune alerte</span>}
            {[...ALERTS].reverse().filter((s) => shown[s]).map((s) => <span key={s}><i className={`fill-${s}`} />{SEVERITY[s]}<b>{number(shown[s])}</b></span>)}
            <small>{count(shown.other, "autre événement", "autres événements")}</small>
          </div>
        )}
      </div>
    </figure>
  );
}
