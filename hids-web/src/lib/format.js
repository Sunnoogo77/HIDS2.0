const dateTime = new Intl.DateTimeFormat("fr-FR", { dateStyle: "medium", timeStyle: "short" });
const clock = new Intl.DateTimeFormat("fr-FR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const day = new Intl.DateTimeFormat("fr-FR", { weekday: "long", day: "numeric", month: "long" });
const shortDay = new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "short" });
const relative = new Intl.RelativeTimeFormat("fr", { numeric: "auto" });
const integer = new Intl.NumberFormat("fr-FR");

const format = (f) => (value) => (value ? f.format(new Date(value)) : "jamais");
export const when = format(dateTime);
export const time = format(clock);
export const longDay = format(day);
export const dayLabel = format(shortDay);
export const number = (n) => integer.format(n ?? 0);

export function ago(value) {
  if (!value) return "jamais";
  const seconds = Math.min(0, (new Date(value) - Date.now()) / 1000);
  if (seconds > -45) return "à l'instant";
  for (const [unit, size] of [["day", 86400], ["hour", 3600], ["minute", 60]]) {
    if (-seconds >= size) return relative.format(Math.round(seconds / size), unit);
  }
  return relative.format(-1, "minute");
}

export const count = (n, one, many = `${one}s`) => `${number(n)} ${Math.abs(n) >= 2 ? many : one}`;

/** Jour local au format AAAA-MM-JJ : `toISOString` donnerait celui de Greenwich. */
export const dayKey = (value) => {
  const d = new Date(value);
  return [d.getFullYear(), d.getMonth() + 1, d.getDate()].map((n) => String(n).padStart(2, "0")).join("-");
};

export function bytes(n) {
  if (n < 1024) return count(n, "octet");
  const units = ["Kio", "Mio", "Gio", "Tio"];
  let i = -1;
  do { n /= 1024; i++; } while (n >= 1024 && i < units.length - 1);
  return `${n.toLocaleString("fr-FR", { maximumFractionDigits: 1 })} ${units[i]}`;
}

export function fieldValue(name, value) {
  if (value === undefined || value === null) return "aucun";
  if (name === "size") return bytes(value);
  if (name === "mtime") return when(value > 1e15 ? value / 1e6 : value * 1000);
  if (name === "content") return String(value).slice(0, 24) + "…";
  if (name === "type") return { file: "fichier", dir: "dossier", link: "lien", absent: "absent" }[value] ?? String(value);
  return typeof value === "object" ? JSON.stringify(value) : String(value);
}

/** Ce qu'un changement de droits a de dangereux, s'il l'est. */
export function modeWarning(before, after) {
  const old = parseInt(before ?? "0", 8), now = parseInt(after ?? "0", 8);
  if (now & ~old & 0o4000) return "Setuid : ce programme s'exécute désormais avec les droits de son propriétaire.";
  if (now & ~old & 0o2000) return "Setgid : ce programme s'exécute désormais avec les droits de son groupe.";
  if (now & ~old & 0o002) return "Tout compte de la machine peut désormais écrire ici.";
  return null;
}

export function download(name, content, type) {
  const url = URL.createObjectURL(new Blob([content], { type }));
  Object.assign(document.createElement("a"), { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function csv(rows) {
  const cell = (value) => {
    let text = String(value ?? "");
    // Un tableur exécuterait un nom de fichier qui commence par « = ».
    if (/^[=+\-@\t\r]/.test(text)) text = `'${text}`;
    return `"${text.replaceAll('"', '""')}"`;
  };
  return "\uFEFF" + rows.map((row) => row.map(cell).join(";")).join("\r\n");
}
