import secrets
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from backend.auth import get_current_user
from backend.database import get_db
from backend.models import Group, GroupGamePreference, GroupMember, User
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


class GamePreferenceUpdate(BaseModel):
    game_key: str
    is_favorite: bool | None = None
    is_hidden: bool | None = None


def _generate_invite_code(db: Session) -> str:
    while True:
        code = secrets.token_hex(4).upper()
        exists = db.scalar(select(Group).where(Group.invite_code == code))
        if not exists:
            return code


def _claim_pending_invites(db: Session, user: User) -> None:
    """Vincula automáticamente invitaciones hechas por SteamID antes de que el usuario iniciara sesión."""
    if not user.steam_id:
        return
    unlinked = db.scalars(
        select(GroupMember)
        .where(GroupMember.steam_id == user.steam_id)
        .where(GroupMember.user_id.is_(None))
    ).all()
    if unlinked:
        for m in unlinked:
            m.user_id = user.id
            m.display_name = user.username
            if user.avatar_url:
                m.avatar_url = user.avatar_url
        db.commit()


def _serialize_group(group: Group) -> dict:
    members = sorted(
        group.members,
        key=lambda m: (0 if m.status == "accepted" else 1, m.id),
    )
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
                "status": m.status,
            }
            for m in members
        ],
    }


def _get_accessible_group(db: Session, group_id: int, user: User) -> Group:
    group = db.get(Group, group_id)
    if not group:
        raise HTTPException(status_code=404, detail="Grupo no encontrado")
    is_member = group.owner_id == user.id or any(
        m.user_id == user.id and m.status == "accepted" for m in group.members
    )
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

    memberships = db.scalars(select(GroupMember).where(GroupMember.user_id == user.id)).all()
    for m in memberships:
        m.steam_id = steam_id

    db.commit()
    _claim_pending_invites(db, user)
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


@router.get("/invites")
def list_pending_invites(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _claim_pending_invites(db, user)

    conditions = [GroupMember.user_id == user.id]
    if user.steam_id:
        conditions.append(GroupMember.steam_id == user.steam_id)

    pending = db.scalars(
        select(GroupMember)
        .where(or_(*conditions))
        .where(GroupMember.status == "pending")
        .order_by(GroupMember.id.desc())
    ).all()

    invites = []
    for m in pending:
        group = db.get(Group, m.group_id)
        if not group:
            continue
        owner = db.get(User, group.owner_id)
        accepted_count = sum(1 for gm in group.members if gm.status == "accepted")
        invites.append(
            {
                "member_id": m.id,
                "group_id": group.id,
                "group_name": group.name,
                "owner_name": owner.username if owner else "Un amigo",
                "member_count": accepted_count,
            }
        )
    return {"invites": invites}


@router.post("/invites/{member_id}/accept")
def accept_invite(
    member_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    member = db.get(GroupMember, member_id)
    if not member or member.status != "pending":
        raise HTTPException(status_code=404, detail="Invitación no encontrada")

    is_target = member.user_id == user.id or (
        user.steam_id is not None and member.steam_id == user.steam_id
    )
    if not is_target:
        raise HTTPException(status_code=403, detail="Esta invitación no es para ti")

    member.user_id = user.id
    member.display_name = user.username
    if user.avatar_url:
        member.avatar_url = user.avatar_url
    if user.steam_id:
        member.steam_id = user.steam_id
    member.status = "accepted"
    member.in_call = True

    db.commit()
    group = db.get(Group, member.group_id)
    db.refresh(group)
    return _serialize_group(group)


@router.post("/invites/{member_id}/reject")
def reject_invite(
    member_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    member = db.get(GroupMember, member_id)
    if not member or member.status != "pending":
        raise HTTPException(status_code=404, detail="Invitación no encontrada")

    is_target = member.user_id == user.id or (
        user.steam_id is not None and member.steam_id == user.steam_id
    )
    if not is_target:
        raise HTTPException(status_code=403, detail="Esta invitación no es para ti")

    db.delete(member)
    db.commit()
    return {"ok": True}


@router.get("/groups")
def list_groups(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    _claim_pending_invites(db, user)

    member_group_ids = (
        select(GroupMember.group_id)
        .where(GroupMember.user_id == user.id)
        .where(GroupMember.status == "accepted")
    )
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
        status="accepted",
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
    db.execute(delete(GroupGamePreference).where(GroupGamePreference.group_id == group.id))
    db.delete(group)
    db.commit()
    return {"ok": True}


@router.post("/groups/{group_id}/leave")
def leave_group(
    group_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    group = _get_accessible_group(db, group_id, user)
    if group.owner_id == user.id:
        raise HTTPException(
            status_code=400,
            detail="Eres el creador de este grupo. Si quieres cerrarlo, usa el botón de eliminar.",
        )

    member = next((m for m in group.members if m.user_id == user.id), None)
    if not member:
        raise HTTPException(status_code=404, detail="No eres miembro de este grupo")

    db.delete(member)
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
        existing.status = "accepted"
        existing.in_call = True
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
        status="accepted",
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

    existing = next((m for m in group.members if m.steam_id == steam_id), None)
    if existing:
        if existing.status == "pending":
            raise HTTPException(
                status_code=400,
                detail="Ese usuario ya tiene una invitación pendiente en este grupo",
            )
        raise HTTPException(status_code=400, detail="Ese usuario de Steam ya está en el grupo")

    summaries = await get_player_summaries([steam_id])
    info = summaries.get(steam_id, {})

    existing_user = db.scalar(select(User).where(User.steam_id == steam_id))
    display_name = (
        (payload.display_name or "").strip()
        or (existing_user.username if existing_user else None)
        or info.get("name")
        or steam_id
    )
    avatar_url = (
        existing_user.avatar_url
        if existing_user and existing_user.avatar_url
        else info.get("avatar_url")
    )

    member = GroupMember(
        group_id=group.id,
        user_id=existing_user.id if existing_user else None,
        display_name=display_name,
        steam_id=steam_id,
        avatar_url=avatar_url,
        in_call=False,
        status="pending",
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
    if member.status != "accepted":
        raise HTTPException(
            status_code=400,
            detail="Este usuario todavía no acepta la invitación al grupo",
        )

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
    if member.user_id == group.owner_id:
        raise HTTPException(status_code=400, detail="No se puede quitar al creador del grupo")

    db.delete(member)
    db.commit()
    return {"ok": True}


@router.put("/groups/{group_id}/game-preferences")
def update_game_preference(
    group_id: int,
    payload: GamePreferenceUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    group = _get_accessible_group(db, group_id, user)
    game_key = payload.game_key.strip()
    if not game_key or len(game_key) > 64:
        raise HTTPException(status_code=400, detail="Identificador de juego inválido")

    pref = db.scalar(
        select(GroupGamePreference)
        .where(GroupGamePreference.group_id == group.id)
        .where(GroupGamePreference.game_key == game_key)
    )

    is_fav = pref.is_favorite if pref else False
    is_hid = pref.is_hidden if pref else False

    if payload.is_favorite is not None:
        is_fav = payload.is_favorite
        if is_fav:
            is_hid = False

    if payload.is_hidden is not None:
        is_hid = payload.is_hidden
        if is_hid:
            is_fav = False

    if not is_fav and not is_hid:
        if pref:
            db.delete(pref)
    else:
        if pref:
            pref.is_favorite = is_fav
            pref.is_hidden = is_hid
        else:
            db.add(
                GroupGamePreference(
                    group_id=group.id,
                    game_key=game_key,
                    is_favorite=is_fav,
                    is_hidden=is_hid,
                )
            )

    db.commit()
    return {"game_key": game_key, "is_favorite": is_fav, "is_hidden": is_hid}


@router.get("/groups/{group_id}/common-games")
async def get_common_games(
    group_id: int,
    played_only: bool = False,
    refresh: bool = False,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    group = _get_accessible_group(db, group_id, user)
    in_call_members = [
        m for m in group.members if m.status == "accepted" and m.in_call
    ]

    if len(in_call_members) < 2:
        raise HTTPException(
            status_code=400,
            detail="Marca al menos 2 miembros aceptados 'en llamada' para calcular juegos en común.",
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

    # Cargar preferencias del grupo (favoritos y ocultos)
    prefs = db.scalars(
        select(GroupGamePreference).where(GroupGamePreference.group_id == group.id)
    ).all()
    pref_map = {p.game_key: p for p in prefs}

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

        game_key = f"steam:{appid}"
        pref = pref_map.get(game_key)

        results.append(
            {
                "game_key": game_key,
                "appid": appid,
                "name": name,
                "total_hours": round(total_hours, 1),
                "players_who_played": players_who_played,
                "total_players": len(libraries),
                "hours_by_member": hours_by_member,
                "image_url": f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/header.jpg",
                "is_favorite": pref.is_favorite if pref else False,
                "is_hidden": pref.is_hidden if pref else False,
            }
        )

    # Primero favoritos, luego actividad del grupo, y ocultos al final
    results.sort(
        key=lambda g: (not g["is_hidden"], g["is_favorite"], g["players_who_played"], g["total_hours"]),
        reverse=True,
    )

    return {
        "common_games": results,
        "included_members": [m.display_name for m, _ in libraries],
        "warnings": warnings,
    }