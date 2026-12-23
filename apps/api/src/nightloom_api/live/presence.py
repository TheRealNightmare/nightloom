"""Who is in a case right now: one entry per open stream, refreshed by its heartbeat."""

import json
import time
import uuid
from dataclasses import dataclass

from redis.asyncio import Redis

PRESENCE_PREFIX = "nightloom:live:presence:"
# An entry not refreshed for this long is gone (its stream died without leaving).
STALE_SECONDS = 45.0
# The whole set expires if no stream refreshes it.
KEY_TTL_SECONDS = 90


@dataclass(frozen=True)
class Present:
    user_id: str
    display_name: str


def _key(case_id: uuid.UUID) -> str:
    return f"{PRESENCE_PREFIX}{case_id}"


async def touch(
    client: Redis, case_id: uuid.UUID, stream_id: str, user_id: uuid.UUID, display_name: str
) -> None:
    """Join, or refresh this stream's entry."""
    key = _key(case_id)
    entry = json.dumps({"u": str(user_id), "n": display_name, "t": time.time()})
    async with client.pipeline(transaction=False) as pipe:
        pipe.hset(key, stream_id, entry)
        pipe.expire(key, KEY_TTL_SECONDS)
        await pipe.execute()


async def leave(client: Redis, case_id: uuid.UUID, stream_id: str) -> None:
    await client.hdel(_key(case_id), stream_id)


async def present(client: Redis, case_id: uuid.UUID) -> list[Present]:
    """The members with a live stream open on the case, by name; stale entries are dropped."""
    key = _key(case_id)
    entries = await client.hgetall(key)
    cutoff = time.time() - STALE_SECONDS
    people: dict[str, str] = {}
    stale: list[bytes | str] = []
    for field, raw in entries.items():
        try:
            entry = json.loads(raw)
            user, name, seen = str(entry["u"]), str(entry["n"]), float(entry["t"])
        except (ValueError, KeyError, TypeError):
            stale.append(field)
            continue
        if seen < cutoff:
            stale.append(field)
        else:
            people[user] = name
    if stale:
        await client.hdel(key, *stale)
    return sorted(
        (Present(user_id=user, display_name=name) for user, name in people.items()),
        key=lambda person: (person.display_name.casefold(), person.user_id),
    )
