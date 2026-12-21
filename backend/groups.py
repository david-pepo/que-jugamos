import secrets
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from backend.auth import get_current_user
from backend.database import get_db
from backend.models import Group, GroupMember, User
from backend.steam import (
    get_owned_games,
    get_player_summaries,
    get_steam_friends,
    resolve_steam_id,
)

router = APIRouter(prefix="/api", tags=["groups"])


class GroupCreate(BaseModel):
    name: str


class MemberAdd(BaseModel):
    steam_input: str
    display_name: str | None = None


class UpdateSteamRequest(BaseModel):
    steam_input: str


def _generate_invite_code(db: Session) -> str:
    while True:
        code = secrets.token_hex(4).upper()
        exists = db.scalar(select(Group).where(Group.invite_code == code))
        if not exists:
            return code


def _serialize_group(group: Group) -> dict:
    members = sorted(group.members, key=lambda m: m.id)
    return {
        "id": group.id,
        "name": group.name,
        "invite_code": group.invite_code,
        "owner_id": group.owner_id,
        "members": [
            {
                "id": m.id,
                "user_id": m.user_id,
                "display_name": m.display_name,
                "steam_id": m.steam_id,
                "avatar_url": m.avatar_url,
                "in_call": m.in_call,
            }
            for m in members
        ],
    }


def _get_accessible_group(db: Session, group_id: int, user: User) -> Group:
    group = db.get(Group, group_id)
    if not group:
        raise HTTPException(status_code=404, detail="Grupo no encontrado")
    is_member = group.owner_id == user.id or any(m.user_id == user.id for m in group.members)
    if not is_member:
        raise HTTPException(status_code=403, detail="No perteneces a este grupo")
    return group


@router.patch("/me/steam")
async def update_my_steam(
    payload: UpdateSteamRequest,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    steam_id = await resolve_steam_id(payload.steam_input)
    user.steam_id = steam_id

    # Actualiza también los registros de grupo donde ya participes
    memberships = db.scalars(select(GroupMember).where(GroupMember.user_id == user.id)).all()
    for m in memberships:
        m.steam_id = steam_id

    db.commit()
    return {"ok": True, "steam_id": steam_id}


@router.get("/steam/friends")
async def list_my_steam_friends(user: User = Depends(get_current_user)):
    if not user.steam_id:
        raise HTTPException(
            status_code=400,
            detail="Tu cuenta no tiene un SteamID vinculado. Vincúlalo primero.",
        )
    friends = await get_steam_friends(user.steam_id)
    return {"friends": friends}


@router.get("/groups")
def list_groups(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    member_group_ids = select(GroupMember.group_id).where(GroupMember.user_id == user.id)
    groups = (
        db.scalars(
            select(Group)
            .where(or_(Group.owner_id == user.id, Group.id.in_(member_group_ids)))
            .order_by(Group.id.asc())
        )
        .unique()
        .all()
    )
    return {"groups": [_serialize_group(g) for g in groups]}


@router.post("/groups")
def create_group(
    payload: GroupCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="El grupo necesita un nombre")

    group = Group(
        name=name,
        invite_code=_generate_invite_code(db),
        owner_id=user.id,
    )
    db.add(group)
    db.flush()

    creator_member = GroupMember(
        group_id=group.id,
        user_id=user.id,
        display_name=user.username,
        steam_id=user.steam_id,
        avatar_url=user.avatar_url,
        in_call=True,
    )
    db.add(creator_member)
    db.commit()
    db.refresh(group)
    return _serialize_group(group)


@router.delete("/groups/{group_id}")
def delete_group(
    group_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    group = _get_accessible_group(db, group_id, user)
    if group.owner_id != user.id:
        raise HTTPException(status_code=403, detail="Solo el creador puede eliminar el grupo")
    db.delete(group)
    db.commit()
    return {"ok": True}


@router.post("/groups/join/{invite_code}")
def join_group_by_code(
    invite_code: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    code = invite_code.strip().upper()
    group = db.scalar(select(Group).where(Group.invite_code == code))
    if not group:
        raise HTTPException(status_code=404, detail="Código de invitación no válido")

    # Si ya estaba en el grupo (o fue agregado manualmente por su SteamID), solo lo vincula
    existing = next(
        (
            m
            for m in group.members
            if m.user_id == user.id or (user.steam_id and m.steam_id == user.steam_id)
        ),
        None,
    )
    if existing:
        existing.user_id = user.id
        existing.display_name = user.username
        if user.avatar_url:
            existing.avatar_url = user.avatar_url
        if user.steam_id:
            existing.steam_id = user.steam_id
        db.commit()
        db.refresh(group)
        return _serialize_group(group)

    new_member = GroupMember(
        group_id=group.id,
        user_id=user.id,
        display_name=user.username,
        steam_id=user.steam_id,
        avatar_url=user.avatar_url,
        in_call=True,
    )
    db.add(new_member)
    db.commit()
    db.refresh(group)
    return _serialize_group(group)


@router.post("/groups/{group_id}/members")
async def add_member(
    group_id: int,
    payload: MemberAdd,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    group = _get_accessible_group(db, group_id, user)
    steam_id = await resolve_steam_id(payload.steam_input)

    if any(m.steam_id == steam_id for m in group.members):
        raise HTTPException(status_code=400, detail="Ese usuario de Steam ya está en el grupo")

    summaries = await get_player_summaries([steam_id])
    info = summaries.get(steam_id, {})

    display_name = (payload.display_name or "").strip() or info.get("name") or steam_id
    avatar_url = info.get("avatar_url")

    member = GroupMember(
        group_id=group.id,
        display_name=display_name,
        steam_id=steam_id,
        avatar_url=avatar_url,
        in_call=True,
    )
    db.add(member)
    db.commit()
    db.refresh(group)
    return _serialize_group(group)


@router.patch("/groups/{group_id}/members/{member_id}/toggle")
def toggle_member_in_call(
    group_id: int,
    member_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    group = _get_accessible_group(db, group_id, user)
    member = next((m for m in group.members if m.id == member_id), None)
    if not member:
        raise HTTPException(status_code=404, detail="Miembro no encontrado")

    member.in_call = not member.in_call
    db.commit()
    return {"id": member.id, "in_call": member.in_call}


@router.delete("/groups/{group_id}/members/{member_id}")
def remove_member(
    group_id: int,
    member_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    group = _get_accessible_group(db, group_id, user)
    member = next((m for m in group.members if m.id == member_id), None)
    if not member:
        raise HTTPException(status_code=404, detail="Miembro no encontrado")

    db.delete(member)
    db.commit()
    return {"ok": True}


@router.get("/groups/{group_id}/common-games")
async def get_common_games(
    group_id: int,
    played_only: bool = False,
    refresh: bool = False,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    group = _get_accessible_group(db, group_id, user)
    in_call_members = [m for m in group.members if m.in_call]

    if len(in_call_members) < 2:
        raise HTTPException(
            status_code=400,
            detail="Marca al menos 2 personas 'en llamada' para calcular juegos en común.",
        )

    warnings: list[str] = []
    libraries: list[tuple[GroupMember, dict[int, dict]]] = []

    for m in in_call_members:
        if not m.steam_id:
            warnings.append(f"{m.display_name} no tiene SteamID vinculado (se omitió).")
            continue

        games = await get_owned_games(db, m.steam_id, force_refresh=refresh)
        if not games:
            warnings.append(
                f"{m.display_name} tiene la biblioteca de Steam privada o sin juegos (se omitió)."
            )
            continue

        libraries.append((m, {g["appid"]: g for g in games}))

    if len(libraries) < 2:
        return {
            "common_games": [],
            "included_members": [m.display_name for m, _ in libraries],
            "warnings": warnings,
        }

    # Intersección de AppIDs entre todos los jugadores con biblioteca pública
    common_ids = set(libraries[0][1].keys())
    for _, lib in libraries[1:]:
        common_ids &= set(lib.keys())

    results = []
    for appid in common_ids:
        name = libraries[0][1][appid]["name"]
        total_hours = 0.0
        players_who_played = 0
        hours_by_member = {}

        for m, lib in libraries:
            h = lib[appid]["hours"]
            total_hours += h
            hours_by_member[m.display_name] = h
            if h > 0:
                players_who_played += 1

        if played_only and players_who_played == 0:
            continue

        results.append(
            {
                "appid": appid,
                "name": name,
                "total_hours": round(total_hours, 1),
                "players_who_played": players_who_played,
                "total_players": len(libraries),
                "hours_by_member": hours_by_member,
                "image_url": f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/header.jpg",
            }
        )

    # Prioriza juegos que más personas ya probaron y luego por horas totales
    results.sort(key=lambda g: (g["players_who_played"], g["total_hours"]), reverse=True)

    return {
        "common_games": results,
        "included_members": [m.display_name for m, _ in libraries],
        "warnings": warnings,
    }