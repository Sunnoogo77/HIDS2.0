/** Vocabulaire de l'interface. Les clés viennent de l'API et de `hids.event/1`. */
export const SEVERITY = {
  critical: "Critique", high: "Élevée", medium: "Moyenne", low: "Faible", info: "Information",
};
export const SEVERITIES = Object.keys(SEVERITY);

export const INTEGRITY = {
  ok: "Conforme", changed: "Modifié", missing: "Absent", error: "Non vérifié", pending: "En attente",
};
/** Éléments qui demandent une décision. */
export const needsReview = (item) => ["changed", "missing", "error"].includes(item.integrity);

export const STATUS = { active: "Active", paused: "En pause", stopped: "Arrêtée" };
export const FREQUENCY = {
  minutely: "Chaque minute", hourly: "Chaque heure", daily: "Chaque jour", weekly: "Chaque semaine",
};
export const KIND = { file: "Fichier", folder: "Dossier", ip: "Adresse IP" };
export const PLURAL = { file: "files", folder: "folders", ip: "ips" };
export const SINGULAR = { files: "file", folders: "folder", ips: "ip" };

export const CATEGORY = {
  file: "Fichiers", folder: "Dossiers", ip: "Adresses IP", engine: "Moteur", auth: "Connexions", audit: "Administration",
};

export const ACTION = {
  baseline_created: "Première empreinte", modified: "Modification", created: "Création", deleted: "Suppression",
  restored: "Retour à la référence", rewritten: "Réécriture", baseline_accepted: "Changement validé",
  scan_failed: "Analyse impossible", connected: "Connexion", disconnected: "Déconnexion",
  started: "Démarrage", started_after_gap: "Reprise après interruption", stopped: "Arrêt", heartbeat: "Signe de vie",
  login_failed: "Connexion refusée", login_blocked: "Connexion bloquée",
  monitoring_added: "Surveillance ajoutée", monitoring_removed: "Surveillance retirée",
  status_changed: "Surveillance modifiée", frequency_changed: "Fréquence modifiée",
  user_created: "Compte créé", user_updated: "Compte modifié", user_deleted: "Compte supprimé",
  password_changed: "Mot de passe changé", events_archived: "Archivage", tampering_detected: "Falsification détectée",
  agent_enrolled: "Agent installé", agent_started: "Agent démarré", agent_stopped: "Agent arrêté",
  agent_offline: "Agent injoignable", agent_online: "Agent de retour", agent_reports_lost: "Relevés perdus",
  agent_conflict: "Agent en double", agent_report_rejected: "Relevé refusé", agent_flooding: "Agent trop bavard",
  agent_refused: "Agent refusé",
  enrollment_created: "Invitation créée", enrollment_cancelled: "Invitation annulée",
  agent_renamed: "Machine renommée", agent_revoked: "Agent révoqué",
  export_changed: "Export modifié", export_failed: "Export en panne", export_restored: "Export rétabli",
};

export const CHANGE = { added: "Ajouté", removed: "Supprimé", modified: "Modifié", moved: "Déplacé" };

export const FIELD = {
  type: "Type", content: "Contenu", size: "Taille", mode: "Droits", uid: "Propriétaire (UID)", gid: "Groupe (GID)",
  link_target: "Cible du lien", xattrs: "Attributs étendus", device: "Périphérique", read_error: "Lecture", mtime: "Modifié le",
  path: "Chemin",
};

export const HOST_STATUS = { online: "En ligne", late: "En retard", offline: "Injoignable", revoked: "Révoquée", pending: "En attente" };

export const techniqueUrl = (id) => `https://attack.mitre.org/techniques/${id.replace(".", "/")}/`;
