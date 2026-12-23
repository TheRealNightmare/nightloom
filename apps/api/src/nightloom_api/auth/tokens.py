"""Personal API tokens: created in the web app, used by the browser extension.

A token is ``nlt_`` and 43 URL-safe characters (32 random bytes). Only its
SHA-256 is stored. It acts as its user, but only on :data:`TOKEN_ROUTES`:
listing cases, adding an entity, finding entities in a text, keeping a file as
evidence, and asking who it belongs to. Never on token management, signing
out or changing a password.
"""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nightloom_api.auth import clock
from nightloom_api.auth.models import ApiToken, User

PREFIX = "nlt_"
# Tokens one user may keep.
MAX_TOKENS_PER_USER = 10
# The lifetimes offered, in days.
LIFETIMES_DAYS = (30, 90, 365)
# last_used_at is written at most this often per token.
TOUCH_EVERY = timedelta(minutes=5)

# (method, route template under the API prefix) a token may call.
TOKEN_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/api-tokens/current"),
        ("GET", "/cases"),
        ("POST", "/cases/{case_id}/entities"),
        ("POST", "/cases/{case_id}/extractions"),
        ("POST", "/cases/{case_id}/evidence-items"),
    }
)


@dataclass(frozen=True)
class NewToken:
    row: ApiToken
    # Shown once, never stored.
    secret: str


def hash_token(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def looks_like_token(value: str) -> bool:
    return value.startswith(PREFIX) and 20 <= len(value) <= 100


async def count(db: AsyncSession, user_id: uuid.UUID) -> int:
    return await db.scalar(select(func.count()).where(ApiToken.user_id == user_id)) or 0


async def create(db: AsyncSession, user_id: uuid.UUID, name: str, days: int) -> NewToken:
    secret = PREFIX + secrets.token_urlsafe(32)
    row = ApiToken(
        user_id=user_id,
        name=name,
        token_hash=hash_token(secret),
        prefix=secret[: len(PREFIX) + 6],
        expires_at=clock.utcnow() + timedelta(days=days),
    )
    db.add(row)
    await db.flush()
    return NewToken(row=row, secret=secret)


async def owned(db: AsyncSession, user_id: uuid.UUID) -> list[ApiToken]:
    rows = await db.scalars(
        select(ApiToken).where(ApiToken.user_id == user_id).order_by(ApiToken.created_at.desc())
    )
    return list(rows)


async def resolve(db: AsyncSession, secret: str) -> tuple[ApiToken, User] | None:
    """The unexpired token and its active user, or None."""
    if not looks_like_token(secret):
        return None
    row = (
        await db.execute(
            select(ApiToken, User)
            .join(User, ApiToken.user_id == User.id)
            .where(ApiToken.token_hash == hash_token(secret))
        )
    ).first()
    if row is None:
        return None
    token, user = row
    if token.expires_at <= clock.utcnow() or not user.is_active:
        return None
    return token, user


async def touch(make_session: async_sessionmaker[AsyncSession], token: ApiToken) -> None:
    """Record that the token was used, at most every :data:`TOUCH_EVERY`.

    In a transaction of its own, so a request that fails still counts.
    """
    now = clock.utcnow()
    if token.last_used_at is not None and now - token.last_used_at < TOUCH_EVERY:
        return
    async with make_session() as db:
        await db.execute(update(ApiToken).where(ApiToken.id == token.id).values(last_used_at=now))
        await db.commit()
