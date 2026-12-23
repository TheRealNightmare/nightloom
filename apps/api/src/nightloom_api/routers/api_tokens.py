"""Personal API tokens for the browser extension: ``/api-tokens``.

Tokens are created, listed and deleted with the session cookie only; a token
cannot manage tokens. ``GET /api-tokens/current`` is for a token: it says
whose it is, so the extension can show who it is signed in as.
"""

import uuid
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.audit import service as audit
from nightloom_api.audit.actions import AuditAction, AuditOutcome, TargetType
from nightloom_api.auth import tokens
from nightloom_api.auth.deps import CurrentSession, CurrentUser, actor_for
from nightloom_api.auth.models import ApiToken
from nightloom_api.infra.db import get_session

router = APIRouter(prefix="/api-tokens", tags=["api tokens"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
TOO_MANY = f"You can keep at most {tokens.MAX_TOKENS_PER_USER} API tokens. Delete one first."
NOT_FOUND = "No such API token."
NOT_A_TOKEN = "Send an API token to ask whose it is."  # noqa: S105 - a message


class TokenCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    days: int = Field(default=90)


class TokenOut(BaseModel):
    id: uuid.UUID
    name: str
    prefix: str
    created_at: datetime
    expires_at: datetime
    last_used_at: datetime | None

    @classmethod
    def build(cls, row: ApiToken) -> "TokenOut":
        return cls.model_validate(row, from_attributes=True)


class TokenList(BaseModel):
    items: list[TokenOut]
    max_tokens: int
    lifetimes_days: list[int]


class NewTokenOut(BaseModel):
    # Shown once: Nightloom keeps only its hash.
    token: str
    item: TokenOut


class TokenOwner(BaseModel):
    user_id: uuid.UUID
    display_name: str
    token: TokenOut


@router.get("", response_model=TokenList)
async def list_tokens(ctx: CurrentSession, db: DbSession) -> TokenList:
    """Your API tokens, newest first (signed in; not with a token)."""
    rows = await tokens.owned(db, ctx.user.id)
    return TokenList(
        items=[TokenOut.build(row) for row in rows],
        max_tokens=tokens.MAX_TOKENS_PER_USER,
        lifetimes_days=list(tokens.LIFETIMES_DAYS),
    )


@router.post("", response_model=NewTokenOut, status_code=status.HTTP_201_CREATED)
async def create_token(
    body: TokenCreate, request: Request, ctx: CurrentSession, db: DbSession
) -> NewTokenOut:
    """Create an API token; the response is the only time it is shown."""
    user = ctx.user
    if body.days not in tokens.LIFETIMES_DAYS:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            f"Choose a lifetime of {', '.join(str(d) for d in tokens.LIFETIMES_DAYS)} days.",
        )
    if await tokens.count(db, user.id) >= tokens.MAX_TOKENS_PER_USER:
        raise HTTPException(status.HTTP_409_CONFLICT, TOO_MANY)
    new = await tokens.create(db, user.id, body.name, body.days)
    await audit.record(
        db,
        action=AuditAction.API_TOKEN_CREATE,
        outcome=AuditOutcome.SUCCESS,
        actor=actor_for(request, user),
        target_type=TargetType.API_TOKEN,
        target_id=new.row.id,
        details={"name": new.row.name, "prefix": new.row.prefix, "days": body.days},
    )
    await db.commit()
    return NewTokenOut(token=new.secret, item=TokenOut.build(new.row))


@router.get("/current", response_model=TokenOwner)
async def current_token(request: Request, user: CurrentUser) -> TokenOwner:
    """Whose this API token is (with a token only)."""
    token = getattr(request.state, "api_token", None)
    if not isinstance(token, ApiToken):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, NOT_A_TOKEN)
    return TokenOwner(user_id=user.id, display_name=user.display_name, token=TokenOut.build(token))


@router.delete("/{token_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_token(
    token_id: uuid.UUID, request: Request, ctx: CurrentSession, db: DbSession
) -> Response:
    """Delete one of your API tokens; it stops working at once."""
    user = ctx.user
    row = await db.scalar(
        select(ApiToken).where(ApiToken.id == token_id, ApiToken.user_id == user.id)
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, NOT_FOUND)
    details = {"name": row.name, "prefix": row.prefix}
    await db.delete(row)
    await audit.record(
        db,
        action=AuditAction.API_TOKEN_DELETE,
        outcome=AuditOutcome.SUCCESS,
        actor=actor_for(request, user),
        target_type=TargetType.API_TOKEN,
        target_id=token_id,
        details=details,
    )
    await db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
