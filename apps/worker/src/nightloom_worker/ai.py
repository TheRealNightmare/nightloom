"""Testing users' AI providers and writing AI case summaries (see :mod:`nightloom_api.ai`).

Only the worker decrypts a key, right before the request, and only the
worker talks to providers. A public provider is reached through the same
guarded client as Shuttles (public addresses only, checked when connecting,
no redirects); a local model server (one of ``NIGHTLOOM_AI_LOCAL_URLS``)
through a plain client limited to that address. The test lists the
provider's models; its outcome, or why it failed, goes back on the provider.
"""

import logging
import uuid
from collections.abc import Awaitable, Callable
from functools import partial

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from nightloom_api.ai import agent, extraction, service, summary
from nightloom_api.ai.client import MAX_RESPONSE_BYTES, Completion, LlmClient, LlmError, make_client
from nightloom_api.ai.crypto import KeyDecryptionError, decrypt_key
from nightloom_api.ai.models import (
    AgentConversation,
    AgentMessage,
    AiExtraction,
    AiProvider,
    AiSummary,
)
from nightloom_api.auth import clock
from nightloom_api.auth.models import User
from nightloom_api.cases.access import Capability, can, effective_role
from nightloom_api.cases.models import Case, CaseMember
from nightloom_api.config import Settings
from nightloom_api.scans.profiles import list_profiles
from nightloom_sdk.http import GuardedHTTPTransport, GuardTransport, ShuttleHttpClient, user_agent
from nightloom_sdk.registry import ShuttleRegistry

logger = logging.getLogger(__name__)

TIMEOUT_SECONDS = 30.0
# Writing a summary can take a while, above all on a local model server.
SUMMARY_TIMEOUT_SECONDS = 200.0
# Read limits stop a little above the client's own, so the client's error is the one shown.
READ_LIMIT = MAX_RESPONSE_BYTES + 1

HttpFactory = Callable[[bool], httpx.AsyncClient]
# Reads a case's graph for a summary (Neo4j in the worker; a stand-in in tests).
GraphReader = Callable[[uuid.UUID], Awaitable[summary.CaseGraph]]

KEY_UNREADABLE = (
    "The stored API key cannot be read (the instance's NIGHTLOOM_AI_SECRET may have "
    "changed). Enter the key again."
)
NOT_SET_UP = "AI providers are not set up on this instance (NIGHTLOOM_AI_SECRET is unset)."


def default_http(local: bool, timeout: float = TIMEOUT_SECONDS) -> httpx.AsyncClient:
    """The client for one provider: guarded for public ones, plain for a local server."""
    common: dict[str, object] = {
        "headers": {"User-Agent": user_agent()},
        "timeout": httpx.Timeout(timeout),
        "follow_redirects": False,
        "trust_env": False,
    }
    if local:
        return httpx.AsyncClient(**common)  # type: ignore[arg-type]
    return ShuttleHttpClient(
        transport=GuardTransport(
            GuardedHTTPTransport(), limiter=None, max_response_bytes=READ_LIMIT
        ),
        max_response_bytes=READ_LIMIT,
        **common,
    )


def _key(settings: Settings, provider: AiProvider) -> str | None:
    """The provider's key, decrypted (None: a local server without one)."""
    if provider.key_ciphertext is None or provider.key_nonce is None:
        return None
    secret = settings.ai_secret_bytes
    if secret is None:
        raise LlmError("bad_request", NOT_SET_UP)
    return decrypt_key(
        secret, provider.user_id, provider.id, provider.key_nonce, provider.key_ciphertext
    )


def _check_local(settings: Settings, provider: AiProvider) -> None:
    # A local server must still be one the operator allows.
    if provider.local and provider.base_url not in settings.ai_local_base_urls:
        raise LlmError(
            "bad_request", "This local model server is no longer allowed on this instance."
        )


def _client(provider: AiProvider, http: httpx.AsyncClient, key: str | None) -> LlmClient:
    if provider.api == "anthropic":
        return make_client("anthropic", http, provider.base_url, key)
    return make_client("openai", http, provider.base_url, key)


async def _models(settings: Settings, provider: AiProvider, http_factory: HttpFactory) -> list[str]:
    key = _key(settings, provider)
    _check_local(settings, provider)
    async with http_factory(provider.local) as http:
        return await _client(provider, http, key).list_models()


async def run_provider_test(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    provider_id: uuid.UUID,
    http_factory: HttpFactory = default_http,
) -> str | None:
    """Test one provider that is waiting for it; returns its new status (None: nothing done)."""
    async with sessionmaker() as db:
        provider = await db.get(AiProvider, provider_id)
        if provider is None or provider.test_status != "testing":
            return None
        db.expunge(provider)
    models: list[str] | None = None
    message: str | None = None
    try:
        models = await _models(settings, provider, http_factory)
    except KeyDecryptionError:
        message = KEY_UNREADABLE
    except LlmError as error:
        message = str(error)
    except Exception as error:
        # Never the error's text: it could hold a request header.
        logger.error("Testing AI provider %s failed: %s", provider_id, type(error).__name__)
        message = "The test failed unexpectedly."
    async with sessionmaker() as db:
        current = await db.get(AiProvider, provider_id, with_for_update=True)
        # Removed, or changed (a new key) while the test ran: that outcome is not this one.
        if current is None or current.test_status != "testing":
            await db.rollback()
            return None
        await service.record_test(db, current, models=models, message=message)
        await db.commit()
        status = current.test_status
    logger.info("AI provider %s tested: %s.", provider_id, status)
    return status


# --- case summaries ----------------------------------------------------------------------

summary_http: HttpFactory = partial(default_http, timeout=SUMMARY_TIMEOUT_SECONDS)


class SummaryRefusedError(Exception):
    """The summary may no longer be written; the text says why (safe to show)."""


async def _may_still_ask(db: AsyncSession, row: AiSummary, case: Case) -> AiProvider:
    """The provider to use, if the requester and their provider may still write this summary."""
    return await _still_allowed(db, row.requested_by, row.provider_id, case)


async def _still_allowed(
    db: AsyncSession, user_id: uuid.UUID | None, provider_id: uuid.UUID | None, case: Case
) -> AiProvider:
    """The provider, if its owner may still use AI in the case (else SummaryRefusedError)."""
    if user_id is None or provider_id is None:
        raise SummaryRefusedError("The AI provider or its owner is gone.")
    member = await db.execute(
        select(User.role, User.is_active, CaseMember.role)
        .join(CaseMember, CaseMember.user_id == User.id)
        .where(User.id == user_id, CaseMember.case_id == case.id)
    )
    found = member.first()
    if (
        found is None
        or not found[1]
        or not can(effective_role(found[0], found[2]), Capability.RUN_SHUTTLES)
    ):
        raise SummaryRefusedError(
            "The member who asked for it may no longer run lookups in this case."
        )
    provider = await db.get(AiProvider, provider_id)
    if provider is None or provider.user_id != user_id:
        raise SummaryRefusedError("The AI provider was removed.")
    if case.ai_local_only and not provider.local:
        raise SummaryRefusedError(summary.LOCAL_ONLY)
    return provider


async def run_case_summary(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    summary_id: uuid.UUID,
    read_graph: GraphReader,
    http_factory: HttpFactory = summary_http,
) -> str | None:
    """Write one queued summary; returns its new status (None: nothing done)."""
    async with sessionmaker() as db:
        row = await db.get(AiSummary, summary_id, with_for_update=True)
        if row is None or row.status != "queued":
            await db.rollback()
            return None
        case = await db.get(Case, row.case_id)
        if case is None:  # deleted with its case: cannot happen while the row is locked
            await db.rollback()
            return None
        try:
            provider = await _may_still_ask(db, row, case)
        except SummaryRefusedError as refused:
            await summary.finish(
                db, row, request=None, person_skipped=0, completion=None, error=str(refused)
            )
            await db.commit()
            return row.status
        row.status = "running"
        row.started_at = clock.utcnow()
        case_id = case.id
        db.expunge(provider)
        await db.commit()
    request: summary.Request | None = None
    person_skipped = 0
    completion: Completion | None = None
    error: str | None = None
    try:
        graph = await read_graph(case_id)
        person_skipped = graph.person_entities
        if not graph.entities:
            raise LlmError(
                "bad_request",
                "The case has nothing to summarize yet (person-related entities are never sent).",
            )
        request = summary.build_messages(graph)
        key = _key(settings, provider)
        _check_local(settings, provider)
        async with http_factory(provider.local) as http:
            completion = await _client(provider, http, key).complete(
                provider.model or "",
                request.messages,
                max_tokens=summary.MAX_ANSWER_TOKENS,
                temperature=summary.TEMPERATURE,
            )
        if not completion.text.strip():
            completion = None
            error = "The model answered with nothing. Try again, or another model."
    except KeyDecryptionError:
        error = KEY_UNREADABLE
    except LlmError as failure:
        error = str(failure)
    except Exception as failure:
        # Never the error's text: it could hold a request header or case data.
        logger.error("AI summary %s failed: %s", summary_id, type(failure).__name__)
        error = "The summary failed unexpectedly."
    async with sessionmaker() as db:
        current = await db.get(AiSummary, summary_id, with_for_update=True)
        if current is None or current.status != "running":
            await db.rollback()
            return None
        await summary.finish(
            db,
            current,
            request=request,
            person_skipped=person_skipped,
            completion=completion,
            error=error,
        )
        await db.commit()
        status = current.status
    logger.info("AI summary %s: %s.", summary_id, status)
    return status


TOO_LONG = "The provider took too long to answer. Try again, or a faster model."


# --- the agent ---------------------------------------------------------------------------


async def run_agent_reply(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    message_id: uuid.UUID,
    read_graph: GraphReader,
    registry: ShuttleRegistry,
    http_factory: HttpFactory = summary_http,
) -> str | None:
    """Answer one queued question to the agent; returns the answer's new status."""
    async with sessionmaker() as db:
        row = await db.get(AgentMessage, message_id, with_for_update=True)
        if row is None or row.role != "assistant" or row.status != "queued":
            await db.rollback()
            return None
        conversation = await db.get(AgentConversation, row.conversation_id)
        case = await db.get(Case, conversation.case_id) if conversation else None
        if conversation is None or case is None:
            await db.rollback()
            return None
        user_id, case_id = conversation.user_id, case.id
        try:
            provider = await _still_allowed(db, user_id, row.provider_id, case)
        except SummaryRefusedError as refused:
            await agent.finish(
                db,
                row,
                user_id=user_id,
                case_id=case_id,
                data=None,
                person_skipped=0,
                completion=None,
                reply=None,
                error=str(refused),
            )
            await db.commit()
            return row.status
        history = [m for m in await agent.messages_of(db, conversation.id) if m.id != row.id]
        # The question this answer is for is the last message before it.
        question = ""
        if history and history[-1].role == "user":
            question = history.pop().content or ""
        tools = agent.catalogue(
            registry, await list_profiles(db), allow_site_visits=case.allow_site_visits
        )
        row.status = "running"
        for message in history:
            db.expunge(message)
        db.expunge(provider)
        await db.commit()
    data: summary.CaseData | None = None
    person_skipped = 0
    completion: Completion | None = None
    reply: agent.Reply | None = None
    error: str | None = None
    try:
        graph = await read_graph(case_id)
        person_skipped = graph.person_entities
        request = agent.build_messages(graph, tools, history, question)
        data = request.data
        key = _key(settings, provider)
        _check_local(settings, provider)
        async with http_factory(provider.local) as http:
            completion = await _client(provider, http, key).complete(
                provider.model or "",
                request.messages,
                max_tokens=agent.MAX_ANSWER_TOKENS,
                temperature=agent.TEMPERATURE,
            )
        reply = agent.parse_reply(completion.text, tools, data.sent)
    except KeyDecryptionError:
        error = KEY_UNREADABLE
    except (LlmError, agent.AgentError) as failure:
        error = str(failure)
    except Exception as failure:
        # Never the error's text: it could hold a request header or case data.
        logger.error("Agent answer %s failed: %s", message_id, type(failure).__name__)
        error = "The agent failed unexpectedly."
    async with sessionmaker() as db:
        current = await db.get(AgentMessage, message_id, with_for_update=True)
        if current is None or current.status != "running":
            await db.rollback()
            return None
        await agent.finish(
            db,
            current,
            user_id=user_id,
            case_id=case_id,
            data=data,
            person_skipped=person_skipped,
            completion=completion,
            reply=reply,
            error=error,
        )
        await db.commit()
        status = current.status
    logger.info("Agent answer %s: %s.", message_id, status)
    return status


async def fail_unfinished_agent_reply(
    sessionmaker: async_sessionmaker[AsyncSession], message_id: uuid.UUID, message: str
) -> str | None:
    """Record an answer its task gave up on (time limit) as failed, if still unfinished."""
    async with sessionmaker() as db:
        row = await db.get(AgentMessage, message_id, with_for_update=True)
        if row is None or row.status not in {"queued", "running"}:
            await db.rollback()
            return None
        row.status = "failed"
        row.error = message
        row.finished_at = clock.utcnow()
        await db.commit()
        return row.status


async def fail_unfinished_summary(
    sessionmaker: async_sessionmaker[AsyncSession], summary_id: uuid.UUID, message: str
) -> str | None:
    """Record a summary its task gave up on (time limit) as failed, if it is still unfinished."""
    async with sessionmaker() as db:
        row = await db.get(AiSummary, summary_id, with_for_update=True)
        if row is None or row.status not in {"queued", "running"}:
            await db.rollback()
            return None
        await summary.finish(
            db, row, request=None, person_skipped=row.person_skipped, completion=None, error=message
        )
        await db.commit()
        return row.status


# --- finding names in pasted text ---------------------------------------------------------


async def run_extraction(
    sessionmaker: async_sessionmaker[AsyncSession],
    settings: Settings,
    extraction_id: uuid.UUID,
    http_factory: HttpFactory = summary_http,
) -> str | None:
    """Find names in one queued extraction's text; returns its new status."""
    async with sessionmaker() as db:
        row = await db.get(AiExtraction, extraction_id, with_for_update=True)
        if row is None or row.status != "queued":
            await db.rollback()
            return None
        case = await db.get(Case, row.case_id)
        if case is None:
            await db.rollback()
            return None
        try:
            provider = await _still_allowed(db, row.user_id, row.provider_id, case)
        except SummaryRefusedError as refused:
            await extraction.finish(
                db, row, completion=None, names=None, person_skipped=0, error=str(refused)
            )
            await db.commit()
            return row.status
        text = row.source_text or ""
        # Read now: the case may stop allowing person entities while the model works.
        allow_person = case.allow_person_entities
        row.status = "running"
        db.expunge(provider)
        await db.commit()
    completion: Completion | None = None
    names = None
    person_skipped = 0
    error: str | None = None
    try:
        key = _key(settings, provider)
        _check_local(settings, provider)
        async with http_factory(provider.local) as http:
            completion = await _client(provider, http, key).complete(
                provider.model or "",
                extraction.build_messages(text, allow_person=allow_person),
                max_tokens=extraction.MAX_ANSWER_TOKENS,
                temperature=extraction.TEMPERATURE,
            )
        names, person_skipped = extraction.parse_names(
            completion.text, text, allow_person=allow_person
        )
    except KeyDecryptionError:
        error = KEY_UNREADABLE
    except (LlmError, extraction.ExtractionError) as failure:
        error = str(failure)
    except Exception as failure:
        # Never the error's text: it could hold a request header or the pasted text.
        logger.error("Extraction %s failed: %s", extraction_id, type(failure).__name__)
        error = "Finding names failed unexpectedly."
    async with sessionmaker() as db:
        current = await db.get(AiExtraction, extraction_id, with_for_update=True)
        if current is None or current.status != "running":
            await db.rollback()
            return None
        case = await db.get(Case, current.case_id)
        if names is not None and case is not None and not case.allow_person_entities:
            kept = [n for n in names if n.type in extraction.wanted_types(allow_person=False)]
            person_skipped += len(names) - len(kept)
            names = kept
        await extraction.finish(
            db,
            current,
            completion=completion,
            names=names,
            person_skipped=person_skipped,
            error=error,
        )
        await db.commit()
        status = current.status
    logger.info("Extraction %s: %s.", extraction_id, status)
    return status


async def fail_unfinished_extraction(
    sessionmaker: async_sessionmaker[AsyncSession], extraction_id: uuid.UUID, message: str
) -> str | None:
    """Record an extraction its task gave up on (time limit) as failed, if still unfinished."""
    async with sessionmaker() as db:
        row = await db.get(AiExtraction, extraction_id, with_for_update=True)
        if row is None or row.status not in {"queued", "running"}:
            await db.rollback()
            return None
        await extraction.finish(
            db, row, completion=None, names=None, person_skipped=0, error=message
        )
        await db.commit()
        return row.status


__all__ = [
    "TOO_LONG",
    "GraphReader",
    "HttpFactory",
    "default_http",
    "fail_unfinished_agent_reply",
    "fail_unfinished_extraction",
    "fail_unfinished_summary",
    "run_agent_reply",
    "run_case_summary",
    "run_extraction",
    "run_provider_test",
    "summary_http",
]
