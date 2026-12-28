"""Crée un compte ou réinitialise son mot de passe, en local.

    python -m app.scripts.create_admin --username alice

Le mot de passe est demandé au clavier, ou lu dans HIDS_ADMIN_PASSWORD. Il n'est
pas accepté en argument : il resterait dans l'historique du shell.
"""
import argparse
import getpass
import os
import sys


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--username", required=True)
    parser.add_argument("--email", help="par défaut : <username>@local")
    parser.add_argument("--no-admin", action="store_true", help="compte en lecture seule")
    parser.add_argument("--reset-password", action="store_true", help="pour un compte existant")
    args = parser.parse_args()

    password = os.environ.get("HIDS_ADMIN_PASSWORD")
    if not password:
        password = getpass.getpass("Mot de passe : ")
        if password != getpass.getpass("Confirmation : "):
            print("Les mots de passe diffèrent.", file=sys.stderr)
            return 2

    from pydantic import ValidationError
    from sqlalchemy import select

    from app.db.migrations import migrate
    from app.db.models import User
    from app.db.session import read_tx
    from app.models.user import UserCreate
    from app.services import user_service

    migrate()
    actor = {"type": "system", "name": f"console:{getpass.getuser()}"}
    with read_tx() as db:
        user = db.scalar(select(User).where(User.username == args.username))
    try:
        if user and args.reset_password:
            user_service.change_password(user.id, password, actor, check_current=False)
            print(f"Mot de passe de {user.username} changé, sessions révoquées.")
        elif user:
            print(f"{user.username} existe déjà. Ajoutez --reset-password pour changer son mot de passe.")
            return 1
        else:
            user = user_service.create_user(UserCreate(
                username=args.username, email=args.email or f"{args.username}@local",
                password=password, is_admin=not args.no_admin), actor)
            print(f"Compte {user.username} créé" + (" (administrateur)." if user.is_admin else "."))
    except ValidationError as exc:
        print(f"{exc.errors()[0]['loc'][0]} : valeur refusée", file=sys.stderr)
        return 2
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
