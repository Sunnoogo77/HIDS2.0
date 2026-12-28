#!/bin/sh
# Donne à un conteneur vide les fichiers sensibles d'un serveur, puis lance l'agent.
set -eu
if [ ! -e /etc/ssh/sshd_config ]; then
    mkdir -p /etc/ssh /etc/sudoers.d /etc/cron.d /etc/systemd/system /root/.ssh /var/www/html
    printf 'Port 22\nPermitRootLogin no\nPasswordAuthentication no\nAllowUsers alice deploy\n' >/etc/ssh/sshd_config
    printf 'root ALL=(ALL:ALL) ALL\n%%sudo ALL=(ALL:ALL) ALL\n' >/etc/sudoers
    printf '17 * * * * root run-parts /etc/cron.hourly\n' >/etc/crontab
    printf 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIExempleAlice alice@portable\n' >/root/.ssh/authorized_keys
    printf '<h1>Bienvenue</h1>\n' >/var/www/html/index.html
    chmod 600 /root/.ssh/authorized_keys
    chmod 440 /etc/sudoers
fi
exec hids agent
