"""HUB sign-in with e-mail and password (no Google).

/api/auth/* is public in the request policy, so routes that need a session
read the Authorization header themselves.
"""
from typing import Optional

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from services import password_store as store
from utils.oauth import create_dashboard_session_token, is_authorized_email
from utils.user_context import context_for_email, context_from_authorization, normalize_email

router = APIRouter(prefix="/api/auth/password", tags=["auth-password"])


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    password: str = Field(min_length=1, max_length=store.MAX_LENGTH)


class ChangeRequest(BaseModel):
    current_password: str = Field(default="", max_length=store.MAX_LENGTH)
    new_password: str = Field(min_length=1, max_length=store.MAX_LENGTH)


class TemporaryRequest(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    temporary_password: str = Field(min_length=1, max_length=store.MAX_LENGTH)


def _session(authorization: Optional[str]) -> dict:
    return context_from_authorization(authorization, required=True)


def _primary_owner_email() -> str:
    try:
        from services.member_storage import primary_email
        return primary_email()
    except Exception:
        return ""


def _require_admin(authorization: Optional[str]) -> dict:
    context = _session(authorization)
    primary = _primary_owner_email()
    email = normalize_email(context.get("email"))
    if not primary or email != primary:
        raise HTTPException(status_code=403, detail="Somente o dono principal do HUB pode definir senhas da equipe.")
    return context


def _token_for(email: str) -> tuple[str, dict]:
    name = email.split("@", 1)[0]
    token = create_dashboard_session_token({"sub": f"password:{email}", "email": email, "name": name, "picture": ""}, source="dashboard")
    context = context_for_email(email, name, "", touch_login=True)
    return token, context


@router.post("/login")
async def password_login(body: LoginRequest):
    email = normalize_email(body.email)
    try:
        info = store.verify_login(email, body.password)
    except store.LockedOut as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except store.PasswordError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    if not is_authorized_email(email):
        raise HTTPException(status_code=401, detail="E-mail ou senha incorretos.")
    token, context = _token_for(email)
    return {
        "success": True,
        "auth_token": token,
        "must_change": info["must_change"],
        "user": {"email": email, "name": context.get("name") or email.split("@", 1)[0], "role": context["role"],
                 "workspace_id": context.get("workspace_id"), "workspace_name": context.get("workspace_name")},
    }


@router.get("/me")
async def password_me(authorization: Optional[str] = Header(default=None)):
    context = _session(authorization)
    email = normalize_email(context.get("email"))
    info = store.status(email)
    return {**info, "is_admin": bool(_primary_owner_email()) and email == _primary_owner_email()}


@router.post("/change")
async def password_change(body: ChangeRequest, authorization: Optional[str] = Header(default=None)):
    context = _session(authorization)
    email = normalize_email(context.get("email"))
    try:
        info = store.change_password(email, body.current_password, body.new_password)
    except store.PasswordError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, **info}


@router.get("/team")
async def password_team(authorization: Optional[str] = Header(default=None)):
    _require_admin(authorization)
    return {"members": store.team_status()}


@router.post("/team")
async def password_set_temporary(body: TemporaryRequest, authorization: Optional[str] = Header(default=None)):
    context = _require_admin(authorization)
    try:
        info = store.set_temporary_password(body.email, body.temporary_password, context.get("email") or "")
    except store.PasswordError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, **info}
