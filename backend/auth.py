import os
import secrets
from urllib.parse import urlencode

import httpx
from dotenv import load_dotenv
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.database import get_db
from backend.models import User

load_dotenv()

router = APIRouter(prefix="/auth", tags=["auth"])

DISCORD_API = "https://discord.com/api/v10"
DISCORD_AUTH_URL = "https://discord.com/oauth2/authorize"


def get_optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    user_id = request.session.get("user_id")
    if not user_id:
        return None
    return db.get(User, user_id)


def get_current_user(user: User | None = Depends(get_optional_user)) -> User:
    if not user:
        raise HTTPException(status_code=401, detail="Debes iniciar sesión con Discord")
    return user


@router.get("/discord/login")
def discord_login(request: Request):
    client_id = os.getenv("DISCORD_CLIENT_ID")
    redirect_uri = os.getenv("DISCORD_REDIRECT_URI")
    if not client_id or not redirect_uri:
        raise HTTPException(status_code=500, detail="Falta configurar Discord en .env")

    state = secrets.token_urlsafe(16)
    request.session["oauth_state"] = state

    params = urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "identify connections",
            "state": state,
        }
    )
    return RedirectResponse(f"{DISCORD_AUTH_URL}?{params}")


@router.get("/discord/callback")
async def discord_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
    db: Session = Depends(get_db),
):
    if error:
        raise HTTPException(status_code=400, detail=f"Discord canceló el login: {error}")

    expected_state = request.session.pop("oauth_state", None)
    if not code or not state or state != expected_state:
        raise HTTPException(status_code=400, detail="Estado OAuth inválido. Intenta iniciar sesión de nuevo.")

    client_id = os.getenv("DISCORD_CLIENT_ID")
    client_secret = os.getenv("DISCORD_CLIENT_SECRET")
    redirect_uri = os.getenv("DISCORD_REDIRECT_URI")

    async with httpx.AsyncClient(timeout=15) as client:
        # 1. Intercambiar el código temporal por un access_token
        token_resp = await client.post(
            f"{DISCORD_API}/oauth2/token",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": redirect_uri,
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        if token_resp.status_code != 200:
            raise HTTPException(
                status_code=400,
                detail=f"Error obteniendo token de Discord: {token_resp.text}",
            )
        access_token = token_resp.json()["access_token"]
        headers = {"Authorization": f"Bearer {access_token}"}

        # 2. Pedir datos del perfil de Discord
        user_resp = await client.get(f"{DISCORD_API}/users/@me", headers=headers)
        if user_resp.status_code != 200:
            raise HTTPException(status_code=400, detail="No se pudo leer tu perfil de Discord")
        d_user = user_resp.json()

        # 3. Pedir conexiones vinculadas para buscar Steam automáticamente
        steam_id = None
        conn_resp = await client.get(f"{DISCORD_API}/users/@me/connections", headers=headers)
        if conn_resp.status_code == 200:
            for conn in conn_resp.json():
                if conn.get("type") == "steam":
                    steam_id = conn.get("id")
                    break

    discord_id = d_user["id"]
    username = d_user.get("global_name") or d_user["username"]
    avatar_hash = d_user.get("avatar")
    avatar_url = (
        f"https://cdn.discordapp.com/avatars/{discord_id}/{avatar_hash}.png"
        if avatar_hash
        else None
    )

    # 4. Guardar o actualizar usuario en PostgreSQL (Neon)
    user = db.scalar(select(User).where(User.discord_id == discord_id))
    if not user:
        user = User(
            discord_id=discord_id,
            username=username,
            avatar_url=avatar_url,
            steam_id=steam_id,
        )
        db.add(user)
    else:
        user.username = username
        user.avatar_url = avatar_url
        if steam_id:
            user.steam_id = steam_id

    db.commit()
    db.refresh(user)

    # 5. Guardar sesión segura en cookie
    request.session["user_id"] = user.id
    return RedirectResponse("/")


@router.get("/me")
def get_me(user: User | None = Depends(get_optional_user)):
    if not user:
        return {"authenticated": False, "user": None}
    return {
        "authenticated": True,
        "user": {
            "id": user.id,
            "discord_id": user.discord_id,
            "username": user.username,
            "avatar_url": user.avatar_url,
            "steam_id": user.steam_id,
        },
    }


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return {"ok": True}