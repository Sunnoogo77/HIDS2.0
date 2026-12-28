// src/lib/api.js
const BASE = import.meta.env.VITE_API_BASE || "";

/** Appelé quand le serveur refuse la session : jeton expiré ou révoqué. */
let onUnauthorized = () => {};
export const setUnauthorizedHandler = (fn) => { onUnauthorized = fn; };

async function fetchJson(path, { method = "GET", token, body, form } = {}) {
    const url = `${BASE}${path}`;
    const headers = {};
    if (token) headers["Authorization"] = `Bearer ${token}`;
    if (!form) headers["Content-Type"] = "application/json";

    const res = await fetch(url, {
        method,
        headers,
        body: form ? body : body ? JSON.stringify(body) : undefined,
    });

    const ct = res.headers.get("content-type") || "";
    const txt = await res.text();

    if (!res.ok) {
        let data = null;
        try { if (ct.includes("application/json")) data = JSON.parse(txt); } catch { /* réponse illisible */ }
        // Les erreurs de validation arrivent sous forme de liste.
        if (Array.isArray(data?.detail)) data.detail = data.detail.map((d) => d.msg.replace(/^Value error, /, "")).join(" ; ");
        if (res.status === 401 && token) onUnauthorized();
        const err = new Error(data?.detail || `HTTP ${res.status} ${res.statusText}`);
        err.status = res.status;
        err.body = data ?? txt;
        throw err;
    }
    try { return ct.includes("application/json") ? JSON.parse(txt) : txt; }
    catch { return txt; }
}

/* -------------------------------- Utilities -------------------------------- */
const qs = (obj = {}) =>
    Object.entries(obj)
        .filter(([, v]) => v !== undefined && v !== null && v !== "")
        .map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`)
        .join("&");

/* ------------------------------ Public API --------------------------------- */
export const api = {
    /* ------------------ Auth ------------------ */
    login: (username, password) =>
        fetchJson("/auth/login", {
        method: "POST",
        form: true,
        body: new URLSearchParams({ username, password }),
        }),
    me: (t) => fetchJson("/users/me", { token: t }),

    /* -------------- Monitoring --------------- */
    listFiles:   (t)        => fetchJson("/monitoring/files", { token: t }),
    createFile:  (t, d)     => fetchJson("/monitoring/files", { method: "POST", token: t, body: d }),
    deleteFile:  (t, id)    => fetchJson(`/monitoring/files/${id}`, { method: "DELETE", token: t }),
    scanNowFile: (t, id)    => fetchJson(`/monitoring/files/${id}/scan-now`, { method: "POST", token: t }),

    listFolders: (t)        => fetchJson("/monitoring/folders", { token: t }),
    createFolder:(t, d)     => fetchJson("/monitoring/folders", { method: "POST", token: t, body: d }),
    deleteFolder:(t, id)    => fetchJson(`/monitoring/folders/${id}`, { method: "DELETE", token: t }),
    scanNowFolder:(t, id)   => fetchJson(`/monitoring/folders/${id}/scan-now`, { method: "POST", token: t }),

    listIps:     (t)        => fetchJson("/monitoring/ips", { token: t }),
    createIp:    (t, d)     => fetchJson("/monitoring/ips", { method: "POST", token: t, body: d }),
    deleteIp:    (t, id)    => fetchJson(`/monitoring/ips/${id}`, { method: "DELETE", token: t }),
    scanNowIp:   (t, id)    => fetchJson(`/monitoring/ips/${id}/scan-now`, { method: "POST", token: t }),

    setFileFreq:   (t, id, frequency) => fetchJson(`/monitoring/files/${id}/frequency`,   { method: "PATCH", token: t, body: { frequency } }),
    setFolderFreq: (t, id, frequency) => fetchJson(`/monitoring/folders/${id}/frequency`, { method: "PATCH", token: t, body: { frequency } }),
    setIpFreq:     (t, id, frequency) => fetchJson(`/monitoring/ips/${id}/frequency`,     { method: "PATCH", token: t, body: { frequency } }),

    /* ----------------- Metrics/Reports ---------------- */
    metrics: (t) => fetchJson("/metrics?limit_events=10", { token: t }),
    reports: (t) => fetchJson("/reports?limit_events=50", { token: t }),

    /* ---------------- Network ---------------- */
    listConnections: (t, { since, limit = 500, requireRunning = true } = {}) =>
        fetchJson(`/network/connections?${qs({ since, limit, require_running: requireRunning })}`, { token: t }),

    /* ---------------- Events ---------------- */
    // Format décrit dans docs/EVENT_FORMAT.md
    events: (t, params = {}) => fetchJson(`/events?${qs(params)}`, { token: t }),
    health: (t) => fetchJson("/engine/health", { token: t }),
    verify: (t) => fetchJson("/integrity/verify", { token: t }),

    /* ---------------- Integrity ---------------- */
    // kind : "files" | "folders"
    changes: (t, kind, id) => fetchJson(`/monitoring/${kind}/${id}/changes`, { token: t }),
    history: (t, kind, id) => fetchJson(`/monitoring/${kind}/${id}/history`, { token: t }),
    accept:  (t, kind, id, body) => fetchJson(`/monitoring/${kind}/${id}/accept`, { method: "POST", token: t, body }),

    /* ---------------- Users (Settings) --------------- */
    listUsers:   (t)                 => fetchJson("/users", { token: t }),
    createUser:  (t, { username, email, password, is_admin }) =>
        fetchJson("/users", { method: "POST", token: t, body: { username, email, password, is_admin: !!is_admin } }),
    updateUserPassword: (t, id, { password, currentPassword }) =>
    fetchJson(`/users/${id}/password`, {
        method: "PUT",
        token: t,
        body: { new_password: password, current_password: currentPassword || null }
    }),
    
    deleteUser:  (t, id)             => fetchJson(`/users/${id}`, { method: "DELETE", token: t }),

    /* ---------------- Engine all-in-one --------------- */
    engineState: (t)                 => fetchJson("/engine/state", { token: t }),
    startAll:    (t)                 => fetchJson("/engine/all/start", { method: "POST", token: t }),
    stopAll:     (t)                 => fetchJson("/engine/all/stop",  { method: "POST", token: t }),


    /* ---------------- Engine controls individuels --------------- */
    pauseAllFiles:    (t) => fetchJson("/engine/file/pause-all", { method: "POST", token: t }),
    resumeAllFiles:   (t) => fetchJson("/engine/file/resume-all", { method: "POST", token: t }),
    stopAllFiles:     (t) => fetchJson("/engine/file/stop-all", { method: "POST", token: t }),

    pauseAllFolders:  (t) => fetchJson("/engine/folder/pause-all", { method: "POST", token: t }),
    resumeAllFolders: (t) => fetchJson("/engine/folder/resume-all", { method: "POST", token: t }),
    stopAllFolders:   (t) => fetchJson("/engine/folder/stop-all", { method: "POST", token: t }),

    pauseAllIps:      (t) => fetchJson("/engine/ip/pause-all", { method: "POST", token: t }),
    resumeAllIps:     (t) => fetchJson("/engine/ip/resume-all", { method: "POST", token: t }),
    stopAllIps:       (t) => fetchJson("/engine/ip/stop-all", { method: "POST", token: t }),

    /* utilitaire */
    fetchJson,
};
export default api;
