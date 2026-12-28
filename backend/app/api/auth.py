from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import OAuth2PasswordRequestForm

from app.core.security import client_ip, close_session, create_access_token, get_current_user, open_session
from app.db.models import User
from app.models.auth import Token
from app.models.user import UserRead
from app.services.auth_service import TooManyAttempts, authenticate

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _identified(request: Request, form: OAuth2PasswordRequestForm = Depends()) -> User:
    try:
        user = authenticate(form.username, form.password, client_ip(request))
    except TooManyAttempts as exc:
        raise HTTPException(429, "Trop d'échecs, réessayez plus tard",
                            headers={"Retry-After": str(exc.retry_after)}) from None
    if user is None:
        raise HTTPException(401, "Nom d'utilisateur ou mot de passe incorrect")
    return user


@router.post("/login", response_model=Token)
def login(user: User = Depends(_identified)):
    """Pour les scripts et le terminal : le jeton est rendu à l'appelant."""
    return Token(access_token=create_access_token(user))


@router.post("/session", response_model=UserRead)
def start_session(request: Request, response: Response, user: User = Depends(_identified)):
    """Pour l'interface web : le jeton reste dans un cookie que la page ne peut pas lire."""
    open_session(request, response, user)
    return user


@router.delete("/session", status_code=204, dependencies=[Depends(get_current_user)])
def end_session(response: Response):
    close_session(response)
