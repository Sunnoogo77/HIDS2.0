"""Jetons d'accès et contrôle des droits."""
from datetime import timedelta

import jwt
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordBearer

from app.core.audit_key import same
from app.core.clock import utcnow
from app.core.config import settings
from app.db.models import User
from app.db.session import read_tx

ALGORITHM = "HS256"
ISSUER = "hids-web"

# Session de l'interface. HttpOnly : une page piégée ne peut pas lire le jeton.
COOKIE = "hids_session"
# Un site tiers ne peut pas ajouter cet en-tête sans l'accord du serveur (CORS),
# ce qui l'empêche d'agir avec le cookie de l'utilisateur.
COOKIE_HEADER = "X-HIDS-Request"
SAFE_METHODS = ("GET", "HEAD", "OPTIONS")

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login", auto_error=False)


def create_access_token(user: User) -> str:
    now = utcnow()
    return jwt.encode(
        {
            "iss": ISSUER, "sub": str(user.id), "key": user.session_key,
            # Pour l'affichage seulement : les droits sont relus en base.
            "username": user.username, "is_admin": user.is_admin,
            "iat": now, "exp": now + timedelta(minutes=settings.TOKEN_MINUTES),
        },
        settings.JWT_SECRET, algorithm=ALGORITHM,
    )


def user_from_token(token: str | None) -> User | None:
    """Utilisateur actif désigné par un jeton encore valable, sinon None."""
    if not token:
        return None
    try:
        claims = jwt.decode(token, settings.JWT_SECRET, algorithms=[ALGORITHM], issuer=ISSUER,
                            options={"require": ["exp", "sub", "key"]})
        user_id = int(claims["sub"])
    except (jwt.PyJWTError, ValueError):
        return None
    with read_tx() as db:
        user = db.get(User, user_id)
    # `key` change avec le mot de passe, le rôle ou la désactivation du compte.
    if user is None or not user.is_active or not user.session_key or not same(user.session_key, claims["key"]):
        return None
    return user


def open_session(request: Request, response: Response, user: User) -> None:
    https = "https" in (request.url.scheme, request.headers.get("x-forwarded-proto"))
    response.set_cookie(COOKIE, create_access_token(user), max_age=settings.TOKEN_MINUTES * 60,
                        httponly=True, samesite="strict", secure=https)


def close_session(response: Response) -> None:
    response.delete_cookie(COOKIE, httponly=True, samesite="strict")


def get_current_user(request: Request, token: str | None = Depends(oauth2_scheme)) -> User:
    if token is None and (request.method in SAFE_METHODS or COOKIE_HEADER in request.headers):
        token = request.cookies.get(COOKIE)
    user = user_from_token(token)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Session invalide ou expirée",
                            headers={"WWW-Authenticate": "Bearer"})
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Réservé aux administrateurs")
    return user


def actor(request: Request, user: User) -> dict:
    """Auteur d'une action, tel qu'il figure dans les événements."""
    return {"type": "user", "name": user.username, "ip": client_ip(request)}


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None
