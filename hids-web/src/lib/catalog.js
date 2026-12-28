/** Rapproche les chemins surveillés du catalogue des chemins sensibles. */
const compiled = new Map();
function matcher(pattern) {
  if (!compiled.has(pattern)) {
    // Comme `fnmatch` côté serveur : `*` traverse les dossiers.
    const source = pattern.split("*").map((s) => s.replace(/[.+?^${}()|[\]\\]/g, "\\$&")).join(".*");
    compiled.set(pattern, new RegExp(`^${source}$`, "s"));
  }
  return compiled.get(pattern);
}

const normalize = (path) => {
  const p = path.replaceAll("\\", "/");
  return p[1] === ":" ? p.toLowerCase() : p;
};

/** Un dossier est expliqué par ce qu'il contient : `/etc/ssh` par `/etc/ssh/*`. */
export const explain = (catalog, path) => [path, `${path}/`].map(normalize)
  .map((p) => catalog.find((c) => matcher(c.pattern).test(p))).find(Boolean);

/** Chemin concret à surveiller pour une entrée, ou null si elle vise un compte précis. */
export function suggestion({ pattern }) {
  if (pattern.startsWith("*/")) return { kind: "file", path: `/root/${pattern.slice(2).replace(/\*$/, "")}` };
  if (pattern.endsWith("/*")) return { kind: "folder", path: pattern.slice(0, -2) };
  if (pattern === "/etc/cron.*") return { kind: "folder", path: "/etc/cron.d" };
  if (["/etc/profile*", "/etc/ld.so.conf*", "/etc/modules*"].includes(pattern)) return { kind: "file", path: pattern.slice(0, -1) };
  if (pattern.endsWith("*")) return { kind: "folder", path: pattern.slice(0, -1) };
  return { kind: "file", path: pattern };
}

/** Élément qui couvre une entrée. Un seul fichier de `/usr/bin` ne couvre pas `/usr/bin*`. */
export function coveredBy(entry, items) {
  const { kind, path } = suggestion(entry);
  return items.find((item) => {
    const own = normalize(item.path);
    return own === path || (kind === "file" && matcher(entry.pattern).test(own))
      || (item.kind === "folder" && path.startsWith(own.endsWith("/") ? own : `${own}/`));
  });
}

/** Le minimum à surveiller sur un serveur Linux. */
export const ESSENTIALS = [
  { kind: "file", path: "/etc/passwd" }, { kind: "file", path: "/etc/shadow" }, { kind: "file", path: "/etc/group" },
  { kind: "file", path: "/etc/sudoers" }, { kind: "folder", path: "/etc/sudoers.d" },
  { kind: "folder", path: "/etc/ssh" }, { kind: "file", path: "/root/.ssh/authorized_keys" },
  { kind: "folder", path: "/etc/pam.d" }, { kind: "file", path: "/etc/ld.so.preload" },
  { kind: "file", path: "/etc/crontab" }, { kind: "folder", path: "/etc/cron.d" },
  { kind: "folder", path: "/etc/systemd/system" }, { kind: "file", path: "/etc/hosts" },
];
