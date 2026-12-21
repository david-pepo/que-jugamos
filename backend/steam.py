import os
import re
from datetime import datetime, timedelta, timezone

import httpx
from fastapi import HTTPException
from sqlalchemy.orm import Session

from backend.models import SteamCache

STEAM_API = "https://api.steampowered.com"
CACHE_TTL = timedelta(hours=6)


def _get_steam_key() -> str:
    key = os.getenv("STEAM_API_KEY")
    if not key:
        raise HTTPException(status_code=500, detail="Falta STEAM_API_KEY en el archivo .env")
    return key


async def resolve_steam_id(raw_input: str) -> str:
    """Acepta un SteamID64, una URL de perfil o un nombre personalizado (vanity URL)."""
    text = raw_input.strip().rstrip("/")
    if not text:
        raise HTTPException(status_code=400, detail="Ingresa un SteamID64 o URL de perfil")

    if re.fullmatch(r"\d{17}", text):
        return text

    profile_match = re.search(r"steamcommunity\.com/profiles/(\d{17})", text)
    if profile_match:
        return profile_match.group(1)

    vanity_match = re.search(r"steamcommunity\.com/id/([^/?#]+)", text)
    vanity = vanity_match.group(1) if vanity_match else text

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(
            f"{STEAM_API}/ISteamUser/ResolveVanityURL/v1/",
            params={"key": _get_steam_key(), "vanityurl": vanity},
        )
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail="Error consultando ResolveVanityURL en Steam")

        data = resp.json().get("response", {})
        if data.get("success") != 1 or not data.get("steamid"):
            raise HTTPException(status_code=404, detail=f"No se encontró el perfil de Steam: {vanity}")
        return data["steamid"]


async def get_player_summaries(steam_ids: list[str]) -> dict[str, dict]:
    """Obtiene nombre y avatar de hasta varios SteamIDs en lotes de 100."""
    if not steam_ids:
        return {}

    key = _get_steam_key()
    result: dict[str, dict] = {}

    async with httpx.AsyncClient(timeout=15) as client:
        for i in range(0, len(steam_ids), 100):
            batch = steam_ids[i : i + 100]
            resp = await client.get(
                f"{STEAM_API}/ISteamUser/GetPlayerSummaries/v2/",
                params={"key": key, "steamids": ",".join(batch)},
            )
            if resp.status_code != 200:
                continue
            players = resp.json().get("response", {}).get("players", [])
            for p in players:
                result[p["steamid"]] = {
                    "name": p.get("personaname", p["steamid"]),
                    "avatar_url": p.get("avatarfull") or p.get("avatarmedium"),
                }

    return result


async def get_owned_games(db: Session, steam_id: str, force_refresh: bool = False) -> list[dict]:
    """Devuelve los juegos de un SteamID usando caché en PostgreSQL (6 horas)."""
    now = datetime.now(timezone.utc)
    cache = db.get(SteamCache, steam_id)

    if cache and not force_refresh:
        updated = cache.updated_at
        if updated.tzinfo is None:
            updated = updated.replace(tzinfo=timezone.utc)
        if now - updated < CACHE_TTL:
            return cache.games or []

    async with httpx.AsyncClient(timeout=20) as client:
        resp = await client.get(
            f"{STEAM_API}/IPlayerService/GetOwnedGames/v1/",
            params={
                "key": _get_steam_key(),
                "steamid": steam_id,
                "include_appinfo": 1,
                "include_played_free_games": 1,
                "format": "json",
            },
        )
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail=f"Steam devolvió HTTP {resp.status_code}")

        raw_games = resp.json().get("response", {}).get("games", [])

    games = [
        {
            "appid": g["appid"],
            "name": g.get("name") or f"App {g['appid']}",
            "hours": round(g.get("playtime_forever", 0) / 60, 1),
        }
        for g in raw_games
    ]

    if cache:
        cache.games = games
        cache.updated_at = now
    else:
        cache = SteamCache(steam_id=steam_id, games=games, updated_at=now)
        db.add(cache)
    db.commit()

    return games


async def get_steam_friends(steam_id: str) -> list[dict]:
    """Devuelve la lista de amigos de Steam del usuario con nombre y avatar."""
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(
            f"{STEAM_API}/ISteamUser/GetFriendList/v1/",
            params={
                "key": _get_steam_key(),
                "steamid": steam_id,
                "relationship": "friend",
            },
        )
        if resp.status_code == 401:
            raise HTTPException(
                status_code=403,
                detail="Tu lista de amigos en Steam es privada. Cambia la privacidad de 'Lista de amigos' a Pública en Steam.",
            )
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail="No se pudo obtener la lista de amigos de Steam")

        friends_raw = resp.json().get("friendslist", {}).get("friends", [])

    friend_ids = [f["steamid"] for f in friends_raw]
    summaries = await get_player_summaries(friend_ids)

    friends = [
        {
            "steam_id": sid,
            "name": summaries.get(sid, {}).get("name", sid),
            "avatar_url": summaries.get(sid, {}).get("avatar_url"),
        }
        for sid in friend_ids
    ]
    friends.sort(key=lambda f: f["name"].lower())
    return friends