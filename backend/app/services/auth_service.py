"""Mots de passe et connexion."""
import bcrypt
from sqlalchemy import select

from app.core.ratelimit import FailureLimiter
from app.db.models import User
from app.db.session import read_tx
from app.events import store

WINDOW = 300
# Par adresse et compte : un attaquant ne peut pas bloquer l'administrateur
# qui se connecte depuis une autre adresse.
account_limiter = FailureLimiter(5, WINDOW)
address_limiter = FailureLimiter(30, WINDOW)

MIN_LENGTH = 12
MAX_BYTES = 72  # limite de bcrypt : au-delà, les octets seraient ignorés
_DUMMY = bcrypt.hashpw(b"no such user", bcrypt.gensalt())


class TooManyAttempts(Exception):
    def __init__(self, retry_after: int):
        self.retry_after = retry_after


def check_policy(password: str, username: str) -> None:
    if len(password) < MIN_LENGTH:
        raise ValueError(f"Le mot de passe doit faire au moins {MIN_LENGTH} caractères")
    if len(password.encode()) > MAX_BYTES:
        raise ValueError(f"Le mot de passe ne doit pas dépasser {MAX_BYTES} octets")
    if len(set(password)) < 5 or username.lower() in password.lower():
        raise ValueError("Le mot de passe est trop facile à deviner")


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    data = password.encode("utf-8", "surrogatepass")
    if len(data) > MAX_BYTES:
        return False
    try:
        return bcrypt.checkpw(data, hashed.encode())
    except ValueError:
        return False


def authenticate(username: str, password: str, ip: str | None) -> User | None:
    account, address = f"{ip}|{username[:256].lower()}", ip or "?"
    wait = max(account_limiter.retry_after(account), address_limiter.retry_after(address))
    if wait:
        raise TooManyAttempts(wait)

    with read_tx() as db:
        user = db.scalar(select(User).where(User.username == username))
    # Même coût que le compte existe ou non, pour ne pas révéler lesquels existent.
    valid = verify_password(password, user.password_hash if user else _DUMMY.decode())
    if user and valid and user.is_active:
        account_limiter.reset(account)
        return user

    failures = account_limiter.fail(account)
    total = address_limiter.fail(address)
    # On ne journalise un nom que s'il existe : on y tape parfois son mot de passe.
    name = user.username if user else None
    who = {"type": "anonymous", "name": name, "ip": ip}
    if failures == account_limiter.limit or total == address_limiter.limit:
        store.emit(category="auth", action="login_blocked", severity="high", actor=who,
                   message=f"Connexions bloquées depuis {ip} après {max(failures, total)} échecs",
                   details={"failures": max(failures, total), "window_seconds": WINDOW})
    elif failures == 1:
        store.emit(category="auth", action="login_failed", severity="low", actor=who,
                   message=f"Échec de connexion depuis {ip}")
    return None
