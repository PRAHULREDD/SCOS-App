from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user, oauth2_scheme
from app.core.auth import (
    create_access_token,
    create_refresh_token,
    create_ws_ticket,
    decode_refresh_token,
    get_password_hash,
    revoke_token,
    verify_password,
)
from app.core.limiter import limiter
from app.db.database import get_db
from app.models.domain import User
from app.repositories.user_repo import user_repo
from app.schemas.requests import UserRegister

router = APIRouter()


@router.post("/register")
@limiter.limit("5/minute")
async def register(
    request: Request,
    user_data: UserRegister,
    db: AsyncSession = Depends(get_db)
):
    existing_user = await user_repo.get_by_email(db, user_data.email)
    if existing_user:
        # Return uniform response to prevent account email enumeration
        return JSONResponse(content={"message": "Registration processed. Please login."})

    new_user_data = {
        "email": user_data.email,
        "name": user_data.name,
        "password_hash": get_password_hash(user_data.password),
        "role": "CITIZEN"
    }

    await user_repo.create(db, obj_in=new_user_data)
    return JSONResponse(content={"message": "Registration processed. Please login."})


@router.post("/login")
@limiter.limit("5/minute")
async def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db)
):
    user = await user_repo.get_by_email(db, form_data.username)
    if not user or not verify_password(form_data.password, user.password_hash):
        raise HTTPException(status_code=400, detail="Incorrect email or password")

    access_token_expires = timedelta(minutes=30)
    access_token = create_access_token(
        data={"sub": user.email, "role": user.role}, expires_delta=access_token_expires
    )
    refresh_token = create_refresh_token(data={"sub": user.email})

    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "role": user.role,
        "name": user.name,
        "user_id": user.id,
        "eco_points": user.eco_points,
    }


class RefreshRequest(BaseModel):
    refresh_token: str


@router.post("/refresh")
async def refresh_access_token(
    req: RefreshRequest,
    db: AsyncSession = Depends(get_db)
):
    payload = decode_refresh_token(req.refresh_token)
    if not payload:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")

    user = await user_repo.get_by_email(db, payload.get("sub"))
    if not user:
        raise HTTPException(status_code=401, detail="User not found")

    # Rotate refresh token by revoking the used one
    revoke_token(req.refresh_token)
    new_access = create_access_token(
        data={"sub": user.email, "role": user.role},
        expires_delta=timedelta(minutes=30),
    )
    new_refresh = create_refresh_token(data={"sub": user.email})
    return {
        "access_token": new_access,
        "refresh_token": new_refresh,
        "token_type": "bearer",
    }


@router.post("/logout")
async def logout(
    token: str = Depends(oauth2_scheme),
    current_user: User = Depends(get_current_user),
):
    revoke_token(token)
    return {"message": "Logged out successfully"}


@router.post("/ws-ticket")
async def issue_ws_ticket(current_user: User = Depends(get_current_user)):
    """Issue a short-lived single-use ticket for WebSocket authentication without exposing JWTs in URLs."""
    ticket = create_ws_ticket(current_user.id, current_user.email, current_user.role)
    return {"ticket": ticket, "expires_in": 30}
