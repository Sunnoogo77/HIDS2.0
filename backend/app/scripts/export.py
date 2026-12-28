"""Export vers un SIEM : contrôle, essai, état et reprise.

    python -m app.scripts.export check            relit export.json
    python -m app.scripts.export test             envoie un événement d'essai partout
    python -m app.scripts.export status           ce qui est parti, ce qui attend
    python -m app.scripts.export resend NOM --after 0   renvoie depuis un numéro
"""
import argparse
import json
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    commands.add_parser("test")
    commands.add_parser("status")
    again = commands.add_parser("resend")
    again.add_argument("name")
    again.add_argument("--after", type=int, required=True, help="dernier numéro à ne pas renvoyer (0 : tout)")
    args = parser.parse_args()

    from app.export import config as export_config

    try:
        config = export_config.load()
    except export_config.ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    if args.command == "check":
        for destination in config.destinations:
            print(f"{destination.name} : {destination.target}")
        print(f"{export_config.config_path()} : {len(config.destinations)} destination(s)")
        return 0

    from app.db.migrations import migrate
    from app.events import store
    from app.export import delivery, transports

    migrate()
    if args.command == "status":
        rows = delivery.status()
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return 0 if all(r["ok"] for r in rows) else 1
    if args.command == "resend":
        try:
            old = delivery.resend(args.name, args.after)
        except ValueError as exc:
            print(exc, file=sys.stderr)
            return 2
        print(f"{args.name} : reprise après {args.after} (était à {old})")
        return 0

    event = store.emit(category="engine", action="export_test", severity="info", message="Essai de l'export")
    event = store.read_after(event.seq - 1, 1)[0][0]
    failed = False
    for destination in config.destinations:
        try:
            error = "événement refusé" if transports.build(destination).send([event]) else None
        except transports.DeliveryError as exc:
            error = str(exc)
        failed = failed or bool(error)
        print(f"{destination.name} : {error or 'reçu'}")
    if any(d.type == "syslog" and d.protocol == "udp" for d in config.destinations):
        print("En UDP, rien ne confirme la réception : vérifiez dans le SIEM.")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
