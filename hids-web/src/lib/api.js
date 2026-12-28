const BASE = import.meta.env.VITE_API_BASE || "/api";

/** Appelé quand le serveur refuse la session : expirée ou révoquée. */
let onUnauthorized = () => {};
export const setUnauthorizedHandler = (fn) => { onUnauthorized = fn; };

const query = (params = {}) => {
  const kept = Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "");
  return kept.length ? `?${new URLSearchParams(kept)}` : "";
};

async function request(path, { method = "GET", body, form, quiet = false } = {}) {
  // Le cookie de session part tout seul ; cet en-tête prouve que la demande vient de l'interface.
  const headers = { "X-HIDS-Request": "1" };
  if (body) headers["Content-Type"] = "application/json";
  let response;
  try {
    response = await fetch(BASE + path, {
      method, headers, body: form ? new URLSearchParams(form) : body && JSON.stringify(body),
    });
  } catch {
    throw Object.assign(new Error("Le serveur ne répond pas."), { status: 0 });
  }
  const json = (response.headers.get("content-type") || "").includes("json");
  const data = json ? await response.json().catch(() => null) : null;
  if (response.ok) return data;

  let message = data?.detail || `Erreur ${response.status}`;
  // Les erreurs de validation arrivent sous forme de liste.
  if (Array.isArray(message)) message = message.map((d) => d.msg.replace(/^Value error, /, "")).join(" ; ");
  if (response.status === 401 && !quiet) onUnauthorized();
  throw Object.assign(new Error(message), { status: response.status });
}

const post = (path, body) => request(path, { method: "POST", body });
const patch = (path, body) => request(path, { method: "PATCH", body });

/** `plural` : "files" | "folders" | "ips". `kind` : "file" | "folder" | "ip". */
export const api = {
  signIn: (username, password) =>
    request("/auth/session", { method: "POST", form: { username, password }, quiet: true }),
  signOut: () => request("/auth/session", { method: "DELETE", quiet: true }),
  me: () => request("/users/me", { quiet: true }),

  catalog: () => request("/monitoring/catalog"),
  list: (plural, params) => request(`/monitoring/${plural}${query(params)}`),
  item: (plural, id) => request(`/monitoring/${plural}/${id}`),
  add: (plural, data) => post(`/monitoring/${plural}`, data),
  remove: (plural, id) => request(`/monitoring/${plural}/${id}`, { method: "DELETE" }),
  scan: (plural, id) => post(`/monitoring/${plural}/${id}/scan-now`),
  setFrequency: (plural, id, frequency) => patch(`/monitoring/${plural}/${id}/frequency`, { frequency }),
  setStatus: (plural, id, status) => patch(`/monitoring/${plural}/${id}/status`, { status }),
  changes: (plural, id) => request(`/monitoring/${plural}/${id}/changes`),
  history: (plural, id, params) => request(`/monitoring/${plural}/${id}/history${query(params)}`),
  accept: (plural, id, signature, reason) => post(`/monitoring/${plural}/${id}/accept`, { signature, reason }),
  browse: (path) => request(`/fs/list${query({ path })}`),

  events: (params) => request(`/events${query(params)}`),
  activity: (params) => request(`/events/activity${query(params)}`),
  report: (params) => request(`/reports${query({ limit_events: 200, ...params })}`),
  health: () => request("/engine/health"),
  verify: () => request("/integrity/verify"),
  exports: () => request("/export"),
  engine: (scope, action) => post(scope === "all" ? `/engine/all/${action}` : `/engine/${scope}/${action}-all`),
  engineState: () => request("/engine/state"),

  users: () => request("/users"),
  addUser: (data) => post("/users", data),
  updateUser: (id, data) => request(`/users/${id}`, { method: "PUT", body: data }),
  setPassword: (id, newPassword, current) =>
    request(`/users/${id}/password`, { method: "PUT", body: { new_password: newPassword, current_password: current || null } }),
  removeUser: (id) => request(`/users/${id}`, { method: "DELETE" }),

  hosts: () => request("/hosts"),
  enrollments: () => request("/hosts/enrollments"),
  /** `hostId` : réinstaller une machine connue en gardant ses références. */
  enrollHost: (name, hostId) => post("/hosts/enroll", { name: name || null, host_id: hostId || null }),
  cancelEnrollment: (id) => request(`/hosts/enrollments/${id}`, { method: "DELETE" }),
  renameHost: (id, name) => patch(`/hosts/${id}`, { name }),
  revokeHost: (id) => request(`/hosts/${id}`, { method: "DELETE" }),

  connections: (params) => request(`/network/connections${query(params)}`),
};

export function socketUrl(path) {
  const url = new URL(BASE, window.location.href);
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  url.pathname = path;
  return url.href;
}
