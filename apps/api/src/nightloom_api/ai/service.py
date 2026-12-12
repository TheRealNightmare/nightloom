"""Users' AI providers: adding, changing, removing and testing them.

The API never talks to a provider: a connection test is a task for the
worker (:mod:`nightloom_worker.ai`), which decrypts the key, lists the
provider's models and records the outcome here (:func:`record_test`).
"""

import ipaddress
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from nightloom_api.ai.crypto import encrypt_key, key_hint
from nightloom_api.ai.models import AiProvider
from nightloom_api.ai.presets import PRESETS, Preset
from nightloom_api.audit import service as audit
from nightloom_api.audit.actions import AuditAction, AuditOutcome, TargetType
from nightloom_api.audit.service import Actor
from nightloom_api.auth import clock
from nightloom_api.auth.models import User
from nightloom_api.config import Settings, normalize_base_url

# The most providers one user may keep.
MAX_PROVIDERS_PER_USER = 10
TEST_ACTOR = Actor.system("ai-test")
# A test still "testing" after this lost its worker and may be started again.
TEST_STALE_AFTER = timedelta(minutes=2)


class AiProviderError(Exception):
    """A request the API refuses, with its HTTP status and a message to show."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


NOT_SET_UP = (
    "AI providers are not set up on this instance: the operator must set "
    "NIGHTLOOM_AI_SECRET (see DEPLOYMENT.md, AI providers)."
)


@dataclass(frozen=True, slots=True)
class Location:
    api: str
    base_url: str
    local: bool


def _is_private_host(host: str) -> bool:
    """Whether a host is obviously not a public internet address (checked again when connecting)."""
    host = host.lower().rstrip(".")
    if host in {"localhost"} or "." not in host:
        return True
    if host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa")):
        return True
    try:
        address = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return not address.is_global


def locate(settings: Settings, preset: Preset, base_url: str | None) -> Location:
    """Where a provider's requests go, checked; raises AiProviderError (422)."""
    if preset.base_url is not None:
        return Location(preset.api, preset.base_url, local=False)
    if not base_url or not base_url.strip():
        raise AiProviderError(422, f"{preset.title} needs a base URL.")
    url = normalize_base_url(base_url)
    if preset.slug == "local":
        allowed = settings.ai_local_base_urls
        if url not in allowed:
            listed = ", ".join(sorted(allowed)) if allowed else "none are allowed"
            raise AiProviderError(
                422,
                "That is not one of this instance's local model servers "
                f"(NIGHTLOOM_AI_LOCAL_URLS: {listed}).",
            )
        return Location(preset.api, url, local=True)
    parts = urlsplit(base_url.strip())
    if parts.scheme.lower() != "https" or not parts.hostname:
        raise AiProviderError(422, "The base URL must be an https:// address.")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise AiProviderError(422, "The base URL may not hold a user name, query or fragment.")
    if _is_private_host(parts.hostname):
        raise AiProviderError(
            422,
            "The base URL must be a public address. A model server on your own network "
            "must be added by the operator as a local model server.",
        )
    return Location(preset.api, url, local=False)


def _host(provider: AiProvider) -> str:
    return urlsplit(provider.base_url).hostname or ""


def _details(provider: AiProvider, **extra: Any) -> dict[str, Any]:
    # Never the key, nor its hint.
    return {
        "preset": provider.preset,
        "label": provider.label,
        "host": _host(provider),
        "model": provider.model,
        **extra,
    }


async def list_providers(db: AsyncSession, user: User) -> list[AiProvider]:
    rows = await db.scalars(
        select(AiProvider)
        .where(AiProvider.user_id == user.id)
        .order_by(AiProvider.created_at, AiProvider.id)
    )
    return list(rows)


async def get_provider(db: AsyncSession, user: User, provider_id: uuid.UUID) -> AiProvider:
    provider = await db.get(AiProvider, provider_id)
    # Another user's provider is "not found", never "forbidden".
    if provider is None or provider.user_id != user.id:
        raise AiProviderError(404, "No such AI provider.")
    return provider


def _set_key(settings: Settings, provider: AiProvider, key: str) -> None:
    secret = settings.ai_secret_bytes
    if secret is None:
        raise AiProviderError(503, NOT_SET_UP)
    provider.key_nonce, provider.key_ciphertext = encrypt_key(
        secret, provider.user_id, provider.id, key
    )
    provider.key_hint = key_hint(key)


async def create_provider(
    db: AsyncSession,
    settings: Settings,
    user: User,
    actor: Actor,
    *,
    preset_slug: str,
    label: str | None,
    base_url: str | None,
    api_key: str | None,
    model: str | None,
) -> AiProvider:
    preset = PRESETS.get(preset_slug)
    if preset is None:
        raise AiProviderError(422, "Unknown provider.")
    if settings.ai_secret_bytes is None:
        raise AiProviderError(503, NOT_SET_UP)
    location = locate(settings, preset, base_url)
    key = (api_key or "").strip() or None
    if preset.needs_key and key is None:
        raise AiProviderError(422, f"{preset.title} needs an API key.")
    count = await db.scalar(
        select(func.count()).select_from(AiProvider).where(AiProvider.user_id == user.id)
    )
    if (count or 0) >= MAX_PROVIDERS_PER_USER:
        raise AiProviderError(
            409, f"You already have {MAX_PROVIDERS_PER_USER} AI providers; remove one first."
        )
    provider = AiProvider(
        id=uuid.uuid4(),
        user_id=user.id,
        preset=preset.slug,
        label=(label or "").strip() or preset.title,
        api=location.api,
        base_url=location.base_url,
        local=location.local,
        model=(model or "").strip() or None,
        # The first one is the default.
        is_default=not count,
        test_status="untested",
        models=[],
    )
    if key is not None:
        _set_key(settings, provider, key)
    db.add(provider)
    await db.flush()
    await audit.record(
        db,
        action=AuditAction.AI_PROVIDER_CREATE,
        outcome=AuditOutcome.SUCCESS,
        actor=actor,
        target_type=TargetType.AI_PROVIDER,
        target_id=provider.id,
        details=_details(provider),
    )
    return provider


async def update_provider(
    db: AsyncSession,
    settings: Settings,
    user: User,
    actor: Actor,
    provider_id: uuid.UUID,
    changes: dict[str, Any],
) -> AiProvider:
    """Changes ``label``, ``model``, ``is_default`` (true only) and/or ``api_key``."""
    provider = await get_provider(db, user, provider_id)
    changed: list[str] = []
    if "label" in changes:
        label = (changes["label"] or "").strip()
        if not label:
            raise AiProviderError(422, "The name cannot be empty.")
        if label != provider.label:
            provider.label = label
            changed.append("label")
    if "model" in changes:
        model = (changes["model"] or "").strip() or None
        if model != provider.model:
            provider.model = model
            changed.append("model")
    if changes.get("is_default") and not provider.is_default:
        await db.execute(
            update(AiProvider)
            .where(AiProvider.user_id == user.id, AiProvider.is_default)
            .values(is_default=False)
        )
        provider.is_default = True
        changed.append("is_default")
    if "api_key" in changes:
        key = (changes["api_key"] or "").strip()
        if not key:
            raise AiProviderError(422, "The new API key is empty.")
        _set_key(settings, provider, key)
        # A new key has not been tested.
        provider.test_status = "untested"
        provider.test_message = None
        provider.models = []
        changed.append("api_key")
    if changed:
        await db.flush()
        await audit.record(
            db,
            action=AuditAction.AI_PROVIDER_UPDATE,
            outcome=AuditOutcome.SUCCESS,
            actor=actor,
            target_type=TargetType.AI_PROVIDER,
            target_id=provider.id,
            details=_details(provider, changed=changed),
        )
    return provider


async def delete_provider(
    db: AsyncSession, user: User, actor: Actor, provider_id: uuid.UUID
) -> None:
    provider = await get_provider(db, user, provider_id)
    was_default = provider.is_default
    details = _details(provider)
    await db.delete(provider)
    await db.flush()
    if was_default:
        # The oldest remaining one becomes the default.
        oldest = await db.scalar(
            select(AiProvider)
            .where(AiProvider.user_id == user.id)
            .order_by(AiProvider.created_at, AiProvider.id)
            .limit(1)
        )
        if oldest is not None:
            oldest.is_default = True
    await audit.record(
        db,
        action=AuditAction.AI_PROVIDER_DELETE,
        outcome=AuditOutcome.SUCCESS,
        actor=actor,
        target_type=TargetType.AI_PROVIDER,
        target_id=provider_id,
        details=details,
    )


async def start_test(db: AsyncSession, user: User, provider_id: uuid.UUID) -> AiProvider:
    """Marks the provider as being tested; the caller commits, then queues the worker's test."""
    provider = await get_provider(db, user, provider_id)
    stale = clock.utcnow() - provider.updated_at > TEST_STALE_AFTER
    if provider.test_status == "testing" and not stale:
        raise AiProviderError(409, "A test of this provider is already running.")
    provider.test_status = "testing"
    provider.test_message = None
    await db.flush()
    return provider


async def record_test(
    db: AsyncSession,
    provider: AiProvider,
    *,
    models: list[str] | None,
    message: str | None,
) -> None:
    """The worker's outcome: the models listed, or why it failed (``message``)."""
    ok = models is not None
    provider.test_status = "ok" if ok else "failed"
    provider.tested_at = clock.utcnow()
    provider.test_message = None if ok else message
    if ok:
        provider.models = models or []
    await audit.record(
        db,
        action=AuditAction.AI_PROVIDER_TEST,
        outcome=AuditOutcome.SUCCESS if ok else AuditOutcome.FAILURE,
        actor=TEST_ACTOR,
        target_type=TargetType.AI_PROVIDER,
        target_id=provider.id,
        details=_details(provider, models=len(models or []))
        if ok
        else _details(provider, error=message),
    )


__all__ = [
    "MAX_PROVIDERS_PER_USER",
    "NOT_SET_UP",
    "AiProviderError",
    "Location",
    "create_provider",
    "delete_provider",
    "get_provider",
    "list_providers",
    "locate",
    "record_test",
    "start_test",
    "update_provider",
]
