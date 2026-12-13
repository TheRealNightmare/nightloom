"""The AI agent's catalogue, its request, and how its JSON answer is checked."""

import json
from datetime import UTC, datetime

import pytest

from nightloom_api.ai import agent
from nightloom_api.ai.agent import AgentError, Tool, build_messages, catalogue, parse_reply
from nightloom_api.ai.models import AgentMessage
from nightloom_api.ai.summary import CaseGraph, case_data
from nightloom_api.graph.repository import EntityRecord, Provenance
from nightloom_api.scans.profiles import BUILT_IN_PROFILES, Profile
from nightloom_core.entities import EntityType, Sensitivity
from nightloom_sdk.registry import default_registry

SEEN = datetime(2026, 11, 1, 12, tzinfo=UTC)


def entity(type_: EntityType, value: str) -> EntityRecord:
    return EntityRecord(
        key=f"{type_.value}:{value.lower()}",
        type=type_,
        value=value,
        sensitivity=Sensitivity.INFRASTRUCTURE,
        provenance=Provenance(
            first_seen=SEEN,
            last_seen=SEEN,
            observation_count=1,
            sources=["shuttle:dns@1.0.0"],
            max_confidence=0.9,
            admiralty="A1",
            evidence_refs=[],
            note=None,
        ),
    )


DOMAIN = entity(EntityType.DOMAIN, "example.org")
ADDRESS = entity(EntityType.IP_ADDRESS, "192.0.2.10")
GRAPH = CaseGraph([DOMAIN, ADDRESS], [], person_entities=1)
TOOLS = [
    Tool("shuttle", "dns", "DNS records", "Looks up records.", frozenset({EntityType.DOMAIN})),
    Tool(
        "profile",
        "ip-network-context",
        "IP network context",
        "Who runs an address.",
        frozenset({EntityType.IP_ADDRESS}),
    ),
]
SENT = case_data(GRAPH, with_keys=True).sent


def test_the_catalogue_offers_no_people_no_active_scans_and_visits_only_when_allowed() -> None:
    registry = default_registry()
    tools = catalogue(registry, BUILT_IN_PROFILES, allow_site_visits=False)
    names = {(tool.kind, tool.name) for tool in tools}
    assert ("shuttle", "dns") in names
    assert ("shuttle", "rdap") in names
    for excluded in ("github-user", "gravatar", "hibp-account", "username-presence"):
        assert ("shuttle", excluded) not in names
    assert ("shuttle", "port-check") not in names
    assert ("shuttle", "http-headers") not in names
    assert ("shuttle", "site-files") not in names
    assert ("profile", "quick-domain-recon") in names
    visits = {t.name for t in catalogue(registry, [], allow_site_visits=True)}
    assert {"site-files", "screenshot"} <= visits
    # A profile holding a person-related Shuttle is not offered.
    mixed = Profile("p", "Mixed", "", ("dns", "gravatar"), built_in=False)
    assert all(t.name != "p" for t in catalogue(registry, [mixed], allow_site_visits=True))


def test_the_request_holds_keys_catalogue_and_history() -> None:
    earlier_question = AgentMessage(role="user", status="done", content="What is this?")
    earlier = AgentMessage(
        role="assistant",
        status="done",
        content="One domain.",
        proposals=[
            {"kind": "shuttle", "name": "dns", "entities": [DOMAIN.key], "status": "started"}
        ],
    )
    failed = AgentMessage(role="assistant", status="failed", content=None, proposals=[])
    request = build_messages(GRAPH, TOOLS, [earlier_question, earlier, failed], "And now?")
    roles = [m.role for m in request.messages]
    assert roles == ["system", "user", "assistant", "user"]
    system = request.messages[0].content
    assert system.startswith(agent.SYSTEM_PROMPT)
    assert "- shuttle dns: DNS records. Looks up records. Accepts: domain." in system
    assert "- [domain:example.org] domain example.org" in system
    assert "1 person-related entities are in the case but never shared." in system
    assert json.loads(request.messages[2].content) == {
        "answer": "One domain.",
        "proposals": [{"kind": "shuttle", "name": "dns", "entities": [DOMAIN.key]}],
    }
    assert request.messages[3].content == "And now?"


def test_proposals_are_checked_against_the_catalogue_and_the_data() -> None:
    answer = {
        "answer": "## Next\n- Resolve it.",
        "proposals": [
            {
                "kind": "shuttle",
                "name": "dns",
                "entities": [DOMAIN.key, DOMAIN.key, ADDRESS.key, "domain:not-sent.example"],
                "reason": "See where it points.\nNow.",
            },
            {"kind": "shuttle", "name": "port-check", "entities": [ADDRESS.key]},
            {"kind": "profile", "name": "ip-network-context", "entities": [DOMAIN.key]},
            {"kind": "profile", "name": "ip-network-context", "entities": [ADDRESS.key]},
            "nonsense",
        ],
    }
    reply = parse_reply("```json\n" + json.dumps(answer) + "\n```", TOOLS, SENT)
    assert reply.answer == "## Next\n- Resolve it."
    assert reply.proposals == [
        {
            "kind": "shuttle",
            "name": "dns",
            "title": "DNS records",
            "entities": [DOMAIN.key],
            "values": ["example.org"],
            "reason": "See where it points. Now.",
            "status": "proposed",
        },
        {
            "kind": "profile",
            "name": "ip-network-context",
            "title": "IP network context",
            "entities": [ADDRESS.key],
            "values": ["192.0.2.10"],
            "reason": "",
            "status": "proposed",
        },
    ]
    assert reply.dropped == 3


def test_at_most_five_proposals() -> None:
    one = {"kind": "shuttle", "name": "dns", "entities": [DOMAIN.key]}
    reply = parse_reply(json.dumps({"answer": "x", "proposals": [one] * 7}), TOOLS, SENT)
    assert (len(reply.proposals), reply.dropped) == (5, 2)


def test_prose_is_kept_without_proposals_and_nothing_is_refused() -> None:
    reply = parse_reply("  The case has one domain.  ", TOOLS, SENT)
    assert (reply.answer, reply.proposals) == ("The case has one domain.", [])
    with pytest.raises(AgentError):
        parse_reply("   ", TOOLS, SENT)
    with pytest.raises(AgentError):
        parse_reply('{"answer": "", "proposals": []}', TOOLS, SENT)
