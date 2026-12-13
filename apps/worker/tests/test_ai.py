"""The worker's AI tasks: testing a user's provider, and writing a case summary."""

import hashlib
import json
import uuid
from collections.abc import Callable, Coroutine
from datetime import timedelta
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select

from nightloom_api.ai import service, summary
from nightloom_api.ai.models import (
    AgentConversation,
    AgentMessage,
    AiExtraction,
    AiProvider,
    AiSummary,
    AiUsage,
)
from nightloom_api.ai.summary import CaseGraph
from nightloom_api.audit.models import AuditEvent
from nightloom_api.audit.service import Actor
from nightloom_api.auth import clock
from nightloom_api.auth.models import Role, User
from nightloom_api.cases.models import Case, CaseMember, CaseRole, LegalBasis
from nightloom_api.config import Settings
from nightloom_api.graph.repository import EntityRecord, Provenance
from nightloom_api.infra import Infra
from nightloom_core.entities import EntityType, Sensitivity
from nightloom_sdk.registry import default_registry
from nightloom_worker.ai import (
    KEY_UNREADABLE,
    TOO_LONG,
    fail_unfinished_agent_reply,
    fail_unfinished_extraction,
    fail_unfinished_summary,
    run_agent_reply,
    run_case_summary,
    run_extraction,
    run_provider_test,
)

pytestmark = pytest.mark.db

UserFactory = Callable[..., Coroutine[Any, Any, User]]

SECRET_TEXT = "0123456789abcdef" * 4
SECRET = hashlib.sha256(SECRET_TEXT.encode()).digest()
KEY = "sk-live-0123456789abcdefghijklmnop"
LOCAL = "http://ollama:11434/v1"


def settings_with(secret: str = SECRET_TEXT) -> Settings:
    return Settings(ai_secret=SecretStr(secret), ai_local_urls=LOCAL)


async def provider(
    infra: Infra, make_user: UserFactory, *, preset: str = "openai", status: str = "testing"
) -> uuid.UUID:
    user = await make_user("ada@example.org", Role.ANALYST)
    async with infra.sessionmaker() as db:
        row = await service.create_provider(
            db,
            settings_with(),
            user,
            Actor.system("test"),
            preset_slug=preset,
            label=None,
            base_url=LOCAL if preset == "local" else None,
            api_key=None if preset == "local" else KEY,
            model=None,
        )
        row.test_status = status
        await db.commit()
        return row.id


def http(handler: Callable[[httpx.Request], httpx.Response], seen: list[bool] | None = None) -> Any:
    def factory(local: bool) -> httpx.AsyncClient:
        if seen is not None:
            seen.append(local)
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    return factory


async def stored(infra: Infra, provider_id: uuid.UUID) -> AiProvider:
    async with infra.sessionmaker() as db:
        row = await db.get(AiProvider, provider_id)
        assert row is not None
        return row


async def test_a_good_key_lists_the_models(infra: Infra, make_user: UserFactory) -> None:
    provider_id = await provider(infra, make_user)
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"data": [{"id": "gpt-b"}, {"id": "gpt-a"}]})

    seen: list[bool] = []
    status = await run_provider_test(
        infra.sessionmaker, settings_with(), provider_id, http(handler, seen)
    )
    assert status == "ok"
    assert seen == [False]
    assert str(requests[0].url) == "https://api.openai.com/v1/models"
    assert requests[0].headers["authorization"] == f"Bearer {KEY}"
    row = await stored(infra, provider_id)
    assert (row.test_status, row.models, row.test_message) == ("ok", ["gpt-a", "gpt-b"], None)
    assert row.tested_at is not None


async def test_a_refused_key_says_why_without_the_key(infra: Infra, make_user: UserFactory) -> None:
    provider_id = await provider(infra, make_user)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"error": {"message": f"Bad key {KEY}"}})

    status = await run_provider_test(
        infra.sessionmaker, settings_with(), provider_id, http(handler)
    )
    assert status == "failed"
    row = await stored(infra, provider_id)
    assert row.test_message is not None
    assert "refused the key" in row.test_message
    assert KEY not in row.test_message
    async with infra.sessionmaker() as db:
        events = list(await db.scalars(select(AuditEvent)))
    assert all(KEY not in str(event.details) for event in events)


async def test_a_changed_secret_asks_for_the_key_again(
    infra: Infra, make_user: UserFactory
) -> None:
    provider_id = await provider(infra, make_user)
    status = await run_provider_test(
        infra.sessionmaker,
        settings_with("another-secret-" + "x" * 32),
        provider_id,
        http(lambda request: httpx.Response(200, json={"data": []})),
    )
    assert status == "failed"
    assert (await stored(infra, provider_id)).test_message == KEY_UNREADABLE


async def test_a_local_server_uses_the_plain_client(infra: Infra, make_user: UserFactory) -> None:
    provider_id = await provider(infra, make_user, preset="local")
    seen: list[bool] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert "authorization" not in request.headers
        return httpx.Response(200, json={"data": [{"id": "llama3.2"}]})

    status = await run_provider_test(
        infra.sessionmaker, settings_with(), provider_id, http(handler, seen)
    )
    assert (status, seen) == ("ok", [True])
    # Once the operator removes it from NIGHTLOOM_AI_LOCAL_URLS, it is no longer reached.
    async with infra.sessionmaker() as db:
        row = await db.get(AiProvider, provider_id)
        assert row is not None
        row.test_status = "testing"
        await db.commit()
    seen.clear()
    status = await run_provider_test(
        infra.sessionmaker,
        Settings(ai_secret=settings_with().ai_secret),
        provider_id,
        http(handler, seen),
    )
    assert (status, seen) == ("failed", [])


async def test_only_a_provider_waiting_for_its_test(infra: Infra, make_user: UserFactory) -> None:
    provider_id = await provider(infra, make_user, status="untested")

    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("no request expected")

    assert (
        await run_provider_test(infra.sessionmaker, settings_with(), provider_id, http(handler))
        is None
    )
    assert (
        await run_provider_test(infra.sessionmaker, settings_with(), uuid.uuid4(), http(handler))
        is None
    )


# --- case summaries ----------------------------------------------------------------------

ANSWER = "## Overview\nOne domain.\n## Notable findings\n- example.org resolves.\n"


async def summary_case(
    infra: Infra,
    make_user: UserFactory,
    *,
    preset: str = "openai",
    local_only: bool = False,
    role: CaseRole = CaseRole.OWNER,
) -> tuple[uuid.UUID, uuid.UUID]:
    """A case with a queued summary by Ada; returns (summary ID, case ID)."""
    provider_id = await provider(infra, make_user, preset=preset, status="ok")
    async with infra.sessionmaker() as db:
        row = await db.get(AiProvider, provider_id)
        assert row is not None
        row.model = "gpt-test"
        case = Case(
            title="Example review",
            purpose="Map example.org for its owner.",
            legal_basis=LegalBasis.OWNED_ASSETS,
            ethics_ack_version="1",
            ethics_ack_at=clock.utcnow(),
            ai_local_only=local_only,
            created_by=row.user_id,
        )
        db.add(case)
        await db.flush()
        db.add(CaseMember(case_id=case.id, user_id=row.user_id, role=role))
        queued = AiSummary(
            case_id=case.id,
            requested_by=row.user_id,
            provider_id=row.id,
            preset=row.preset,
            model="gpt-test",
            local=row.local,
        )
        db.add(queued)
        await db.commit()
        return queued.id, case.id


def graph_of(*entities: EntityRecord, person: int = 0) -> Any:
    async def read(case_id: uuid.UUID) -> CaseGraph:
        return CaseGraph(list(entities), [], person_entities=person)

    return read


def record(value: str) -> EntityRecord:
    seen = clock.utcnow()
    return EntityRecord(
        key=f"domain:{value}",
        type=EntityType.DOMAIN,
        value=value,
        sensitivity=Sensitivity.INFRASTRUCTURE,
        provenance=Provenance(
            first_seen=seen,
            last_seen=seen,
            observation_count=1,
            sources=["shuttle:dns@1.0.0"],
            max_confidence=0.9,
            admiralty="A1",
            evidence_refs=[],
            note=None,
        ),
    )


def chat(text: str = ANSWER, requests: list[httpx.Request] | None = None) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        if requests is not None:
            requests.append(request)
        return httpx.Response(
            200,
            json={
                "model": "gpt-test-2026",
                "choices": [{"message": {"content": text}}],
                "usage": {"prompt_tokens": 420, "completion_tokens": 80},
            },
        )

    return http(handler)


async def summary_row(infra: Infra, summary_id: uuid.UUID) -> AiSummary:
    async with infra.sessionmaker() as db:
        row = await db.get(AiSummary, summary_id)
        assert row is not None
        return row


async def test_a_summary_is_written_and_its_usage_kept(
    infra: Infra, make_user: UserFactory
) -> None:
    summary_id, case_id = await summary_case(infra, make_user)
    requests: list[httpx.Request] = []
    status = await run_case_summary(
        infra.sessionmaker,
        settings_with(),
        summary_id,
        graph_of(record("example.org"), person=3),
        chat(requests=requests),
    )
    assert status == "done"
    sent = json.loads(requests[0].content)
    assert str(requests[0].url) == "https://api.openai.com/v1/chat/completions"
    assert requests[0].headers["authorization"] == f"Bearer {KEY}"
    assert sent["model"] == "gpt-test"
    assert "example.org" in sent["messages"][1]["content"]
    # Not the case's title or purpose: free text that may name people.
    assert "Example review" not in requests[0].content.decode()
    assert "Map example.org" not in requests[0].content.decode()
    row = await summary_row(infra, summary_id)
    assert (row.status, row.body, row.error) == ("done", ANSWER.strip(), None)
    assert (row.entities_sent, row.relationships_sent, row.person_skipped) == (1, 0, 3)
    assert (row.input_tokens, row.output_tokens) == (420, 80)
    assert row.started_at is not None
    assert row.finished_at is not None
    async with infra.sessionmaker() as db:
        usage = list(await db.scalars(select(AiUsage)))
    assert [(u.case_id, u.feature, u.model, u.input_tokens) for u in usage] == [
        (case_id, "case_summary", "gpt-test-2026", 420)
    ]


async def test_a_summary_runs_once(infra: Infra, make_user: UserFactory) -> None:
    summary_id, _ = await summary_case(infra, make_user)
    reader = graph_of(record("example.org"))
    assert await run_case_summary(infra.sessionmaker, settings_with(), summary_id, reader, chat())
    again = await run_case_summary(infra.sessionmaker, settings_with(), summary_id, reader, chat())
    assert again is None


async def test_a_refusal_says_why_without_the_key(infra: Infra, make_user: UserFactory) -> None:
    summary_id, _ = await summary_case(infra, make_user)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": f"Slow down {KEY}"}})

    status = await run_case_summary(
        infra.sessionmaker,
        settings_with(),
        summary_id,
        graph_of(record("example.org")),
        http(handler),
    )
    assert status == "failed"
    row = await summary_row(infra, summary_id)
    assert row.error is not None
    assert KEY not in row.error
    async with infra.sessionmaker() as db:
        assert list(await db.scalars(select(AiUsage))) == []


async def test_an_empty_case_is_not_sent(infra: Infra, make_user: UserFactory) -> None:
    summary_id, _ = await summary_case(infra, make_user)
    requests: list[httpx.Request] = []
    status = await run_case_summary(
        infra.sessionmaker, settings_with(), summary_id, graph_of(person=2), chat(requests=requests)
    )
    assert (status, requests) == ("failed", [])
    row = await summary_row(infra, summary_id)
    assert row.error is not None
    assert "person-related entities are never sent" in row.error
    assert row.person_skipped == 2


async def test_a_case_made_local_only_meanwhile_is_not_sent(
    infra: Infra, make_user: UserFactory
) -> None:
    summary_id, _ = await summary_case(infra, make_user, local_only=True)
    requests: list[httpx.Request] = []
    status = await run_case_summary(
        infra.sessionmaker,
        settings_with(),
        summary_id,
        graph_of(record("example.org")),
        chat(requests=requests),
    )
    assert (status, requests) == ("failed", [])
    assert (await summary_row(infra, summary_id)).error == summary.LOCAL_ONLY


async def test_a_member_who_became_a_viewer_meanwhile_is_not_served(
    infra: Infra, make_user: UserFactory
) -> None:
    summary_id, _ = await summary_case(infra, make_user, role=CaseRole.VIEWER)
    status = await run_case_summary(
        infra.sessionmaker, settings_with(), summary_id, graph_of(record("example.org")), chat()
    )
    assert status == "failed"
    error = (await summary_row(infra, summary_id)).error
    assert error is not None
    assert "no longer run lookups" in error


async def test_a_removed_provider_ends_it(infra: Infra, make_user: UserFactory) -> None:
    summary_id, _ = await summary_case(infra, make_user)
    async with infra.sessionmaker() as db:
        for row in await db.scalars(select(AiProvider)):
            await db.delete(row)
        await db.commit()
    status = await run_case_summary(
        infra.sessionmaker, settings_with(), summary_id, graph_of(record("example.org")), chat()
    )
    assert status == "failed"
    assert (await summary_row(infra, summary_id)).error == "The AI provider or its owner is gone."


async def test_a_local_server_is_reached_without_a_key(
    infra: Infra, make_user: UserFactory
) -> None:
    summary_id, _ = await summary_case(infra, make_user, preset="local", local_only=True)
    requests: list[httpx.Request] = []
    status = await run_case_summary(
        infra.sessionmaker,
        settings_with(),
        summary_id,
        graph_of(record("example.org")),
        chat(requests=requests),
    )
    assert status == "done"
    assert str(requests[0].url) == f"{LOCAL}/chat/completions"
    assert "authorization" not in requests[0].headers


async def test_a_summary_past_its_time_limit_is_recorded_as_failed(
    infra: Infra, make_user: UserFactory
) -> None:
    summary_id, _ = await summary_case(infra, make_user)
    assert await fail_unfinished_summary(infra.sessionmaker, summary_id, TOO_LONG) == "failed"
    assert (await summary_row(infra, summary_id)).error == TOO_LONG
    assert await fail_unfinished_summary(infra.sessionmaker, summary_id, TOO_LONG) is None


# --- the agent ---------------------------------------------------------------------------


async def agent_case(
    infra: Infra, make_user: UserFactory, *, role: CaseRole = CaseRole.EDITOR
) -> tuple[uuid.UUID, uuid.UUID]:
    """A case with a question to the agent; returns (the queued answer's ID, case ID)."""
    summary_id, case_id = await summary_case(infra, make_user, role=role)
    async with infra.sessionmaker() as db:
        queued = await db.get(AiSummary, summary_id)
        assert queued is not None
        conversation = AgentConversation(
            case_id=case_id, user_id=queued.requested_by, title="What hosts it?"
        )
        db.add(conversation)
        await db.flush()
        now = clock.utcnow()
        db.add(
            AgentMessage(
                conversation_id=conversation.id,
                role="user",
                content="Earlier?",
                created_at=now - timedelta(minutes=2),
            )
        )
        db.add(
            AgentMessage(
                conversation_id=conversation.id,
                role="assistant",
                status="done",
                content="Earlier answer.",
                proposals=[],
                created_at=now - timedelta(minutes=2),
            )
        )
        db.add(
            AgentMessage(
                conversation_id=conversation.id,
                role="user",
                content="What hosts it?",
                created_at=now,
            )
        )
        reply = AgentMessage(
            conversation_id=conversation.id,
            role="assistant",
            status="queued",
            provider_id=queued.provider_id,
            preset="openai",
            model="gpt-test",
            proposals=[],
            created_at=now,
        )
        db.add(reply)
        await db.commit()
        return reply.id, case_id


async def agent_row(infra: Infra, message_id: uuid.UUID) -> AgentMessage:
    async with infra.sessionmaker() as db:
        row = await db.get(AgentMessage, message_id)
        assert row is not None
        return row


AGENT_ANSWER = json.dumps(
    {
        "answer": "## Hosting\n- example.org is hosted at one address.",
        "proposals": [
            {
                "kind": "shuttle",
                "name": "dns",
                "entities": ["domain:example.org"],
                "reason": "See its records.",
            },
            {"kind": "shuttle", "name": "gravatar", "entities": ["domain:example.org"]},
        ],
    }
)


async def test_the_agent_answers_and_proposes_checked_lookups(
    infra: Infra, make_user: UserFactory
) -> None:
    message_id, case_id = await agent_case(infra, make_user)
    requests: list[httpx.Request] = []
    status = await run_agent_reply(
        infra.sessionmaker,
        settings_with(),
        message_id,
        graph_of(record("example.org"), person=1),
        default_registry(),
        chat(AGENT_ANSWER, requests),
    )
    assert status == "done"
    sent = json.loads(requests[0].content)["messages"]
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "user"]
    assert "[domain:example.org] domain example.org" in sent[0]["content"]
    assert "- shuttle dns:" in sent[0]["content"]
    assert "gravatar" not in sent[0]["content"]
    assert sent[1]["content"] == "Earlier?"
    assert json.loads(sent[2]["content"])["answer"] == "Earlier answer."
    assert sent[3]["content"] == "What hosts it?"
    row = await agent_row(infra, message_id)
    assert row.content == "## Hosting\n- example.org is hosted at one address."
    # The person-related Shuttle was not in the catalogue: its proposal is dropped.
    assert [(p["name"], p["entities"], p["status"]) for p in row.proposals] == [
        ("dns", ["domain:example.org"], "proposed")
    ]
    assert (row.entities_sent, row.person_skipped, row.input_tokens) == (1, 1, 420)
    async with infra.sessionmaker() as db:
        usage = list(await db.scalars(select(AiUsage)))
    assert [(u.feature, u.case_id) for u in usage] == [("agent", case_id)]


async def test_an_unreadable_answer_fails_but_counts(infra: Infra, make_user: UserFactory) -> None:
    message_id, _ = await agent_case(infra, make_user)
    status = await run_agent_reply(
        infra.sessionmaker,
        settings_with(),
        message_id,
        graph_of(record("example.org")),
        default_registry(),
        chat('{"answer": "", "proposals": []}'),
    )
    assert status == "failed"
    row = await agent_row(infra, message_id)
    assert row.error is not None
    assert "not understood" in row.error
    async with infra.sessionmaker() as db:
        assert len(list(await db.scalars(select(AiUsage)))) == 1


async def test_a_member_who_became_a_viewer_gets_no_answer(
    infra: Infra, make_user: UserFactory
) -> None:
    message_id, _ = await agent_case(infra, make_user, role=CaseRole.VIEWER)
    requests: list[httpx.Request] = []
    status = await run_agent_reply(
        infra.sessionmaker,
        settings_with(),
        message_id,
        graph_of(record("example.org")),
        default_registry(),
        chat(AGENT_ANSWER, requests),
    )
    assert (status, requests) == ("failed", [])


async def test_an_answer_past_its_time_limit_is_failed(
    infra: Infra, make_user: UserFactory
) -> None:
    message_id, _ = await agent_case(infra, make_user)
    assert await fail_unfinished_agent_reply(infra.sessionmaker, message_id, TOO_LONG) == "failed"
    assert (await agent_row(infra, message_id)).error == TOO_LONG
    assert await fail_unfinished_agent_reply(infra.sessionmaker, message_id, TOO_LONG) is None


# --- finding names in pasted text ---------------------------------------------------------

PASTED = "বাংলাদেশ ব্যাংক জানিয়েছে, রহিম উদ্দিন example.org দেখেছেন।"


async def extraction_case(
    infra: Infra, make_user: UserFactory, *, allow_person: bool = False
) -> uuid.UUID:
    """A queued extraction of PASTED by Ada, with the rules' domain already found."""
    summary_id, case_id = await summary_case(infra, make_user)
    async with infra.sessionmaker() as db:
        queued = await db.get(AiSummary, summary_id)
        case = await db.get(Case, case_id)
        assert queued is not None
        assert queued.requested_by is not None
        assert case is not None
        case.allow_person_entities = allow_person
        row = AiExtraction(
            case_id=case_id,
            user_id=queued.requested_by,
            use_ai=True,
            provider_id=queued.provider_id,
            preset="openai",
            model="gpt-test",
            status="queued",
            source_text=PASTED,
            findings=[
                {
                    "type": "domain",
                    "value": "example.org",
                    "key": "domain:example.org",
                    "written": "example.org",
                    "context": PASTED,
                    "source": "rules",
                    "english": None,
                }
            ],
        )
        db.add(row)
        await db.commit()
        return row.id


NAMES = json.dumps(
    {
        "entities": [
            {"type": "organization", "name": "বাংলাদেশ ব্যাংক", "english": "Bangladesh Bank"},
            {"type": "person", "name": "রহিম উদ্দিন"},
            {"type": "organization", "name": "Made Up Ltd"},
        ]
    },
    ensure_ascii=False,
)


async def extraction_row(infra: Infra, extraction_id: uuid.UUID) -> AiExtraction:
    async with infra.sessionmaker() as db:
        row = await db.get(AiExtraction, extraction_id)
        assert row is not None
        return row


async def test_names_are_added_to_the_rules_findings_and_the_text_forgotten(
    infra: Infra, make_user: UserFactory
) -> None:
    extraction_id = await extraction_case(infra, make_user)
    requests: list[httpx.Request] = []
    status = await run_extraction(
        infra.sessionmaker, settings_with(), extraction_id, chat(NAMES, requests)
    )
    assert status == "done"
    sent = json.loads(requests[0].content)["messages"]
    assert PASTED in sent[1]["content"]
    assert "Do not list people or places" in sent[0]["content"]
    row = await extraction_row(infra, extraction_id)
    assert row.source_text is None
    assert [(f["type"], f["value"], f["source"], f["english"]) for f in row.findings] == [
        ("domain", "example.org", "rules", None),
        ("organization", "বাংলাদেশ ব্যাংক", "ai", "Bangladesh Bank"),
    ]
    # The person the model named anyway is counted, not offered; the invented name is dropped.
    assert row.person_skipped == 1
    async with infra.sessionmaker() as db:
        usage = list(await db.scalars(select(AiUsage)))
    assert [u.feature for u in usage] == ["extraction"]


async def test_people_are_offered_where_the_case_allows_them(
    infra: Infra, make_user: UserFactory
) -> None:
    extraction_id = await extraction_case(infra, make_user, allow_person=True)
    status = await run_extraction(infra.sessionmaker, settings_with(), extraction_id, chat(NAMES))
    assert status == "done"
    row = await extraction_row(infra, extraction_id)
    assert [f["type"] for f in row.findings] == ["domain", "organization", "person"]


async def test_an_unreadable_answer_fails_and_still_counts(
    infra: Infra, make_user: UserFactory
) -> None:
    extraction_id = await extraction_case(infra, make_user)
    status = await run_extraction(
        infra.sessionmaker, settings_with(), extraction_id, chat("Here you go!")
    )
    assert status == "failed"
    row = await extraction_row(infra, extraction_id)
    assert row.source_text is None
    # The rules' findings stay.
    assert len(row.findings) == 1
    async with infra.sessionmaker() as db:
        assert len(list(await db.scalars(select(AiUsage)))) == 1


async def test_an_extraction_past_its_time_limit_is_failed(
    infra: Infra, make_user: UserFactory
) -> None:
    extraction_id = await extraction_case(infra, make_user)
    assert await fail_unfinished_extraction(infra.sessionmaker, extraction_id, TOO_LONG) == "failed"
    row = await extraction_row(infra, extraction_id)
    assert (row.error, row.source_text) == (TOO_LONG, None)
