#!/bin/sh
# Laboratoire du HIDS : trois fausses machines à attaquer sans risque.
set -eu
cd "$(dirname "$0")"

compose() { docker compose "$@"; }
hids() { compose exec -T -e HIDS_USERNAME=prof -e HIDS_PASSWORD="$mot_de_passe" serveur hids cli "$@"; }
jeton() { hids enroll "$1" --json | sed -n 's/.*"token": *"\([^"]*\)".*/\1/p'; }

demarrer() {
    compose down --volumes --remove-orphans >/dev/null 2>&1 || true
    compose up -d --wait serveur
    mot_de_passe=$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')
    compose exec -T -e HIDS_ADMIN_PASSWORD="$mot_de_passe" serveur hids create-admin --username prof
    JETON_WEB=$(jeton srv-web-01) JETON_DB=$(jeton srv-db-01) JETON_PROF=$(jeton poste-prof)
    export JETON_WEB JETON_DB JETON_PROF
    compose up -d
    for machine in srv-web-01 srv-db-01 poste-prof; do
        essais=0
        until hids hosts --json | grep -q "\"$machine\""; do
            essais=$((essais + 1))
            [ $essais -lt 30 ] || { echo "$machine ne s'est pas inscrite" >&2; exit 1; }
            sleep 1
        done
        hids add --essentials --host "$machine" --every minute >/dev/null
    done
    hids add /usr/bin/find /var/www/html/ --host srv-web-01 --every minute >/dev/null
    echo "Premières empreintes…"
    until hids list --json | grep -q reference_hash && ! hids list --json | grep -q '"integrity": *"pending"'; do sleep 1; done
    cat <<FIN

Le laboratoire est prêt.
  Interface     http://localhost:${HIDS_PORT:-8000}
  Compte        prof
  Mot de passe  $mot_de_passe

Ensuite :       demo/lab.sh attaquer
FIN
}

case ${1:-} in
    demarrer) demarrer ;;
    attaquer) compose exec -T -e PAUSE="${PAUSE:-4}" srv-web-01 sh /lab/attaque.sh ;;
    entrer) compose exec "${2:-srv-web-01}" bash ;;
    falsifier) compose exec -T serveur sh -c 'cd /app && JWT_SECRET=$(cat data/jwt.secret) PYTHONPATH=/app setpriv --reuid=hids --regid=hids --clear-groups python /lab/falsifier.py' ;;
    verifier) compose exec -T serveur hids verify ;;
    comparer) compose exec -T coffre cat /tmp/hids.jsonl | compose exec -T serveur hids verify --copy - ;;
    arreter) compose down --volumes ;;
    *)
        cat >&2 <<'FIN'
usage : demo/lab.sh COMMANDE
  demarrer    lance le serveur, trois machines et le coffre, en repartant de zéro
  attaquer    joue cinq gestes d'intrus sur srv-web-01
  entrer      ouvre un terminal root sur srv-web-01 (ou une autre machine)
  falsifier   maquille le journal du serveur et le rescelle
  verifier    contrôle les sceaux du journal
  comparer    compare le journal à la copie du coffre
  arreter     efface le laboratoire
FIN
        exit 2 ;;
esac
