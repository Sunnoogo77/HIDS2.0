import secrets

from sqlalchemy import func, or_, select

from app.db.models import User
from app.db.session import read_tx, write_tx
from app.events import store
from app.models.user import UserCreate, UserUpdate
from app.services.auth_service import check_policy, hash_password, verify_password


class NotFound(Exception):
    pass


def get_users() -> list[User]:
    with read_tx() as db:
        return list(db.scalars(select(User).order_by(User.id)))


def get_user(user_id: int) -> User | None:
    with read_tx() as db:
        return db.get(User, user_id)


def _get(db, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFound("Utilisateur introuvable")
    return user


def _check_free(db, username: str, email: str, except_id: int | None = None) -> None:
    taken = db.scalar(select(User).where(or_(User.username == username, User.email == email),
                                         User.id != (except_id or 0)))
    if taken:
        raise ValueError("Ce nom ou cette adresse est déjà utilisé")


def _keep_an_admin(db, user: User) -> None:
    others = db.scalar(select(func.count(User.id)).where(User.is_admin, User.is_active, User.id != user.id))
    if user.is_admin and user.is_active and not others:
        raise ValueError("Il doit rester au moins un administrateur actif")


def _audit(db, action: str, severity: str, message: str, user: User, actor: dict, **details) -> None:
    store.append(db, category="audit", action=action, severity=severity, message=message, actor=actor,
                 details={"user_id": user.id, "username": user.username, **details})


def create_user(data: UserCreate, actor: dict) -> User:
    check_policy(data.password, data.username)
    hashed = hash_password(data.password)
    with write_tx() as db:
        _check_free(db, data.username, data.email)
        user = User(username=data.username, email=data.email, password_hash=hashed,
                    is_admin=data.is_admin, is_active=True, session_key=secrets.token_hex(16))
        db.add(user)
        db.flush()
        _audit(db, "user_created", "medium" if user.is_admin else "low",
               f"Compte {user.username} créé" + (" (administrateur)" if user.is_admin else ""),
               user, actor, is_admin=user.is_admin)
        return user


def update_user(user_id: int, data: UserUpdate, actor: dict) -> User:
    with write_tx() as db:
        user = _get(db, user_id)
        changes = {k: v for k, v in data.model_dump(exclude_none=True).items() if getattr(user, k) != v}
        if not changes:
            return user
        _check_free(db, changes.get("username", user.username), changes.get("email", user.email), user.id)
        if changes.get("is_admin") is False or changes.get("is_active") is False:
            _keep_an_admin(db, user)
        for key, value in changes.items():
            setattr(user, key, value)
        if changes.keys() & {"is_admin", "is_active"}:
            user.session_key = secrets.token_hex(16)
        _audit(db, "user_updated", "medium" if changes.get("is_admin") else "low",
               f"Compte {user.username} modifié", user, actor, changes=changes)
        return user


def delete_user(user_id: int, actor: dict) -> None:
    with write_tx() as db:
        user = _get(db, user_id)
        _keep_an_admin(db, user)
        _audit(db, "user_deleted", "medium", f"Compte {user.username} supprimé", user, actor)
        db.delete(user)


def change_password(user_id: int, new: str, actor: dict, current: str | None = None,
                    check_current: bool = True) -> None:
    """Change le mot de passe et révoque toutes les sessions du compte."""
    with read_tx() as db:
        user = _get(db, user_id)
    if check_current and not verify_password(current or "", user.password_hash):
        raise PermissionError("Mot de passe actuel incorrect")
    check_policy(new, user.username)
    hashed = hash_password(new)
    with write_tx() as db:
        user = _get(db, user_id)
        user.password_hash, user.session_key = hashed, secrets.token_hex(16)
        _audit(db, "password_changed", "low", f"Mot de passe de {user.username} changé", user, actor)
