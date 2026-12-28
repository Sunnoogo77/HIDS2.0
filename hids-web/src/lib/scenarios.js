/** Attaques rejouées dans la page « Comprendre ». Rien n'est exécuté : ce sont des textes comparés. */
export const SCENARIOS = [
  {
    id: "ssh", title: "Rouvrir la porte SSH", path: "/etc/ssh/sshd_config", mode: "0644", severity: "high",
    lines: ["Port 22", "PermitRootLogin no", "PasswordAuthentication no", "AllowUsers alice deploy"],
    attack: { replace: { 1: "PermitRootLogin yes", 2: "PasswordAuthentication yes" } },
    goal: "Se connecter à distance en root avec un simple mot de passe, quand il le veut.",
    check: "Comparez avec votre configuration de déploiement. Regardez dans le journal des connexions qui a ouvert une session juste avant.",
    technique: ["T1098.004", "SSH Authorized Keys"],
  },
  {
    id: "key", title: "Laisser sa propre clé", path: "/root/.ssh/authorized_keys", mode: "0600", severity: "critical",
    lines: ["ssh-ed25519 AAAAC3Nza…Qx7f alice@portable"],
    attack: { append: ["ssh-ed25519 AAAAC3Nza…9kLm backup@srv"] },
    goal: "Garder un accès durable. Changer tous les mots de passe ne le ferme pas, et le nom « backup » n'éveille pas les soupçons.",
    check: "Chaque clé doit appartenir à quelqu'un que vous pouvez nommer. Retirez celle que personne ne reconnaît.",
    technique: ["T1098.004", "SSH Authorized Keys"],
  },
  {
    id: "sudo", title: "Devenir root sans mot de passe", path: "/etc/sudoers.d/90-web", mode: "0440", severity: "critical",
    lines: null,
    attack: { create: ["www-data ALL=(ALL) NOPASSWD: ALL"] },
    goal: "Donner tous les droits au compte du site web. La prochaine faille du site suffira pour prendre la machine.",
    check: "Un compte de service n'a jamais besoin de tous les droits. Surveiller le dossier, et non un fichier, est ce qui révèle cet ajout.",
    technique: ["T1548.003", "Sudo and Sudo Caching"],
  },
  {
    id: "cron", title: "Revenir chaque minute", path: "/etc/crontab", mode: "0644", severity: "high",
    lines: ["17 *  * * *  root  run-parts /etc/cron.hourly", "25 6  * * *  root  run-parts /etc/cron.daily"],
    attack: { append: ["*  *  * * *  root  /var/tmp/.cache/update"] },
    goal: "Relancer son programme même après un redémarrage ou un nettoyage incomplet.",
    check: "Un programme lancé depuis /tmp ou /var/tmp, ou caché par un point, est presque toujours suspect.",
    technique: ["T1053.003", "Cron"],
  },
  {
    id: "user", title: "Ajouter un second root", path: "/etc/passwd", mode: "0644", severity: "critical",
    lines: ["root:x:0:0:root:/root:/bin/bash", "alice:x:1000:1000:Alice:/home/alice:/bin/bash"],
    attack: { append: ["sysupd:x:0:0::/var/lib/sysupd:/bin/bash"] },
    goal: "Créer un compte discret dont le numéro 0 en fait l'égal de root.",
    check: "Un seul compte doit porter l'UID 0. Tout autre est une intrusion.",
    technique: ["T1136.001", "Local Account"],
  },
  {
    id: "suid", title: "Piéger un programme sans le toucher", path: "/usr/bin/find", mode: "0755", severity: "critical",
    lines: ["(programme binaire, 224 Kio)"],
    attack: { mode: "4755" },
    goal: "Le programme n'a pas changé d'un octet, mais il s'exécute désormais avec les droits de root pour n'importe qui.",
    check: "Le hash du contenu ne voit rien ici. C'est pourquoi le HIDS relève aussi les droits, le propriétaire et le type.",
    technique: ["T1548.001", "Setuid and Setgid"],
  },
];

/** Lignes du fichier après l'attaque, avec ce qui a bougé. */
export function played({ lines, attack }) {
  const before = (lines || []).map((text, i) => ({ text, was: attack.replace?.[i] ? text : null, now: attack.replace?.[i] || text }));
  const changed = before.flatMap((l) => (l.was ? [{ text: l.was, sign: "-" }, { text: l.now, sign: "+" }] : [{ text: l.text, sign: " " }]));
  return [...changed, ...[...(attack.append || []), ...(attack.create || [])].map((text) => ({ text, sign: "+" }))];
}

/** Le même fichier, validé quatre fois : chaque pas est petit, l'arrivée ne l'est pas. */
export const DRIFT = [
  { reason: "Première empreinte, à l'installation", lines: ["Port 22", "PermitRootLogin no", "PasswordAuthentication no", "AllowUsers alice"] },
  { reason: "Changement de port prévu", lines: ["Port 2222", "PermitRootLogin no", "PasswordAuthentication no", "AllowUsers alice"] },
  { reason: "Compte pour les sauvegardes", lines: ["Port 2222", "PermitRootLogin no", "PasswordAuthentication no", "AllowUsers alice backup"] },
  { reason: "Dépannage du prestataire", lines: ["Port 2222", "PermitRootLogin no", "PasswordAuthentication yes", "AllowUsers alice backup"] },
  { reason: "Maintenance", lines: ["Port 2222", "PermitRootLogin yes", "PasswordAuthentication yes", "AllowUsers alice backup root"] },
];
