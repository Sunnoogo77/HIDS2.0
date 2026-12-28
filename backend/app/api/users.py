from fastapi import APIRouter, Depends, HTTPException, Request

from app.core.security import actor, get_current_user, require_admin
from app.db.models import User
from app.models.user import PasswordChange, UserCreate, UserRead, UserUpdate
from app.services import user_service

router = APIRouter(prefix="/api/users", tags=["users"])


# Déclarée avant /{user_id}, qui sinon capture « me ».
@router.get("/me", response_model=UserRead)
def read_me(user: User = Depends(get_current_user)):
    return user


@router.get("", response_model=list[UserRead], dependencies=[Depends(require_admin)])
def list_users():
    return user_service.get_users()


@router.post("", response_model=UserRead, status_code=201)
def create_user(data: UserCreate, request: Request, admin: User = Depends(require_admin)):
    try:
        return user_service.create_user(data, actor(request, admin))
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.get("/{user_id}", response_model=UserRead, dependencies=[Depends(require_admin)])
def read_user(user_id: int):
    user = user_service.get_user(user_id)
    if user is None:
        raise HTTPException(404, "Utilisateur introuvable")
    return user


@router.put("/{user_id}", response_model=UserRead)
def update_user(user_id: int, data: UserUpdate, request: Request, admin: User = Depends(require_admin)):
    try:
        return user_service.update_user(user_id, data, actor(request, admin))
    except user_service.NotFound as exc:
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.put("/{user_id}/password", status_code=204)
def change_password(user_id: int, data: PasswordChange, request: Request, user: User = Depends(get_current_user)):
    own = user.id == user_id
    if not own and not user.is_admin:
        raise HTTPException(403, "Réservé aux administrateurs")
    try:
        user_service.change_password(user_id, data.new_password, actor(request, user),
                                     current=data.current_password, check_current=own)
    except user_service.NotFound as exc:
        raise HTTPException(404, str(exc)) from None
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None


@router.delete("/{user_id}", status_code=204)
def delete_user(user_id: int, request: Request, admin: User = Depends(require_admin)):
    try:
        user_service.delete_user(user_id, actor(request, admin))
    except user_service.NotFound as exc:
        raise HTTPException(404, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from None
