from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm

from app.core.security import client_ip, create_access_token
from app.models.auth import Token
from app.services.auth_service import TooManyAttempts, authenticate

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=Token)
def login(request: Request, form: OAuth2PasswordRequestForm = Depends()):
    try:
        user = authenticate(form.username, form.password, client_ip(request))
    except TooManyAttempts as exc:
        raise HTTPException(429, "Trop d'échecs, réessayez plus tard",
                            headers={"Retry-After": str(exc.retry_after)}) from None
    if user is None:
        raise HTTPException(401, "Nom d'utilisateur ou mot de passe incorrect")
    return Token(access_token=create_access_token(user))
