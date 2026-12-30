from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ..config import get_settings
from ..models import User, now
from ..schemas import Credentials, UserOut, UserSettings
from ..security import COOKIE, DB, CurrentUser, RateLimiter, hash_password, make_token, verify_password
from ..services import services

router = APIRouter(prefix="/api", tags=["account"])
_attempts = RateLimiter(limit=10, seconds=300)


def _sign_in(response: Response, user: User) -> UserOut:
    s = get_settings()
    response.set_cookie(COOKIE, make_token(user), max_age=s.jwt_hours * 3600, httponly=True, samesite="strict",
                        secure=s.cookie_secure, path="/")
    return UserOut.model_validate(user)


@router.post("/auth/register", status_code=201)
async def register(body: Credentials, request: Request, response: Response, db: DB) -> UserOut:
    _attempts.check(f"register:{request.client.host if request.client else ''}")
    # The first account can always be made; after that the operator decides.
    if not get_settings().allow_registration and await db.scalar(select(func.count()).select_from(User)):
        raise HTTPException(403, "Registration is closed on this server.")
    user = User(email=body.email.lower(), password_hash=hash_password(body.password), settings={})
    db.add(user)
    try:
        await db.commit()
    except IntegrityError as exc:
        raise HTTPException(409, "An account with this email already exists.") from exc
    return _sign_in(response, user)


@router.post("/auth/login")
async def login(body: Credentials, request: Request, response: Response, db: DB) -> UserOut:
    email = body.email.lower()
    _attempts.check(f"login:{request.client.host if request.client else ''}:{email}")
    user = await db.scalar(select(User).where(User.email == email))
    if not verify_password(body.password, user.password_hash if user else None) or user is None:
        raise HTTPException(401, "Email or password is wrong.")
    return _sign_in(response, user)


@router.post("/auth/logout", status_code=204)
async def logout(response: Response) -> None:
    response.delete_cookie(COOKIE, path="/")


@router.get("/me")
async def me(user: CurrentUser) -> UserOut:
    return UserOut.model_validate(user)


@router.post("/me/disclaimer")
async def accept_disclaimer(user: CurrentUser, db: DB) -> UserOut:
    user.disclaimer_at = user.disclaimer_at or now()
    await db.commit()
    return UserOut.model_validate(user)


@router.put("/me/settings")
async def save_settings(body: UserSettings, user: CurrentUser, db: DB) -> UserOut:
    if body.model_profile and body.model_profile not in services.llm_config.profiles:
        raise HTTPException(422, "That model profile does not exist.")
    user.settings = body.model_dump()
    await db.commit()
    return UserOut.model_validate(user)


@router.get("/models")
async def models(_: CurrentUser) -> dict[str, object]:
    config = services.llm_config
    return {"default": config.default, "profiles": [
        {"id": key, "label": p.label, "model": p.model, "available": p.available,
         "hint": None if p.available else f"Set {p.api_key_env} in .env"} for key, p in config.profiles.items()]}
