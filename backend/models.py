from datetime import datetime, timezone
from sqlalchemy import Boolean, Column, DateTime, ForeignKey, Integer, JSON, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.database import Base


def utc_now():
    return datetime.now(timezone.utc)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    discord_id: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    username: Mapped[str] = mapped_column(String(100))
    avatar_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    steam_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    owned_groups: Mapped[list["Group"]] = relationship("Group", back_populates="owner")


class Group(Base):
    __tablename__ = "groups"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    invite_code: Mapped[str] = mapped_column(String(16), unique=True, index=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)

    owner: Mapped["User"] = relationship("User", back_populates="owned_groups")
    members: Mapped[list["GroupMember"]] = relationship(
        "GroupMember", back_populates="group", cascade="all, delete-orphan"
    )


class GroupMember(Base):
    __tablename__ = "group_members"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id", ondelete="CASCADE"))
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    display_name: Mapped[str] = mapped_column(String(100))
    steam_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    in_call: Mapped[bool] = mapped_column(Boolean, default=True)
    status = Column(String(20), nullable=False, default="accepted")
    group: Mapped["Group"] = relationship("Group", back_populates="members")


class SteamCache(Base):
    __tablename__ = "steam_caches"

    steam_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    games: Mapped[list] = mapped_column(JSON, default=list)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )

class GroupGamePreference(Base):
    __tablename__ = "group_game_preferences"
    __table_args__ = (
        UniqueConstraint("group_id", "game_key", name="uq_group_game_pref"),
    )

    id = Column(Integer, primary_key=True, index=True)
    group_id = Column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True)
    game_key = Column(String(64), nullable=False)
    is_favorite = Column(Boolean, nullable=False, default=False)
    is_hidden = Column(Boolean, nullable=False, default=False)

class GroupCustomGame(Base):
    __tablename__ = "group_custom_games"

    id = Column(Integer, primary_key=True, index=True)
    group_id = Column(Integer, ForeignKey("groups.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    game_type = Column(String(20), nullable=False, default="platform")  # "web" o "platform"
    platform = Column(String(40), nullable=False, default="Otra")
    url = Column(String(500), nullable=True)
    created_by_user_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class CustomGameOwner(Base):
    __tablename__ = "custom_game_owners"
    __table_args__ = (
        UniqueConstraint("custom_game_id", "member_id", name="uq_custom_game_owner"),
    )

    id = Column(Integer, primary_key=True, index=True)
    custom_game_id = Column(Integer, ForeignKey("group_custom_games.id", ondelete="CASCADE"), nullable=False, index=True)
    member_id = Column(Integer, ForeignKey("group_members.id", ondelete="CASCADE"), nullable=False, index=True)