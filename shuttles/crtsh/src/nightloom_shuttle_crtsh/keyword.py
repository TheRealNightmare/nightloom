"""The crt.sh keyword Shuttle: lookalike names in recent certificates.

For the input domain's registrable label (``example`` for
``www.example.co.uk``; see :func:`nightloom_core.normalize.lookalike_keyword`)
the Shuttle asks crt.sh, through ``ctx.http`` only, for unexpired
certificates naming anything that contains it (``q=%example%``,
``exclude=expired``). Of the names in certificates issued in the last
:data:`LOOKBACK_DAYS` days it keeps those that contain the keyword and are
**outside** the input's registrable domain, and yields each one's
registrable domain (``example-login.com`` for ``www.example-login.com``) as
a Domain that is ``LOOKALIKE_OF`` the input's registrable domain, most
recently certified first, at most :data:`MAX_LOOKALIKES`. The note names a
certificate's name and when it was issued.

A name containing a word is weak evidence (a C3 lead): the owner of
``example-cars.com`` may have nothing to do with ``example.org``.

crt.sh must scan every name for such a search, so it is slow and often
times out: the search may take up to :data:`KEYWORD_SEARCH_TIMEOUT`, busy
answers are retried, and if crt.sh still does not answer, or the answer is
over the response cap (a very common word), the job fails with a clear
message. Email addresses (person data), IP addresses and invalid names are
dropped and counted; nothing about them is kept.
"""

import asyncio
import time
from collections import Counter
from collections.abc import AsyncIterator, Callable
from datetime import UTC, datetime, timedelta

import httpx

from nightloom_core.entities import EntityType, Sensitivity
from nightloom_core.normalize import NormalizationError, lookalike_keyword, registrable_domain
from nightloom_core.relationships import RelationType
from nightloom_sdk import (
    EntityFinding,
    EntityInput,
    EntityRef,
    FailureReason,
    Finding,
    InputRefusedError,
    Mode,
    RateLimit,
    RefusalReason,
    RelationshipFinding,
    Shuttle,
    ShuttleContext,
    ShuttleFailedError,
    ShuttleMeta,
)
from nightloom_shuttle_crtsh.certificates import parse_entries
from nightloom_shuttle_crtsh.client import (
    Clock,
    CrtShClient,
    InvalidResponseError,
    ResultTooLargeError,
    Sleep,
    SourceUnavailableError,
)
from nightloom_shuttle_crtsh.names import DROP_LABELS, DropReason, in_scope, normalize_name

D = EntityType.DOMAIN

LOOKBACK_DAYS = 90
MAX_LOOKALIKES = 200
TIMEOUT_SECONDS = 300
SEARCH_BUDGET_SECONDS = 240
# A pattern search scans every name crt.sh knows: give it longer than a domain search.
KEYWORD_SEARCH_TIMEOUT = httpx.Timeout(150.0, connect=10.0)

NOTE_NO_KEYWORD = (
    "{domain} gives no keyword to search for (its name is shorter than 4 letters, or "
    "internationalized); nothing was queried."
)
NOTE_KEYWORD = "Searched for certificates naming anything that contains “{keyword}”."
NOTE_REGISTRABLE = "Looked for lookalikes of {domain}, the registrable domain."
NOTE_SUMMARY = (
    "{certificates:,} recent certificate(s) matched; {found:,} lookalike domain(s) outside "
    "{domain}."
)
NOTE_CAPPED = (
    "Kept the {kept:,} most recently certified of {found:,} lookalike domains (the limit)."
)
NOTE_DROPPED = "Dropped {total:,} name(s): {details}."
LOOKALIKE_NOTE = "A certificate issued {date} names {name} (contains “{keyword}”)."

Now = Callable[[], datetime]


def _now() -> datetime:
    return datetime.now(UTC)


class CrtShKeywordShuttle(Shuttle):
    """Domain → domains whose certificates name its keyword (crt.sh). See the module docstring."""

    meta = ShuttleMeta(
        name="crtsh-keyword",
        version="1.0.0",
        title="Lookalike names in certificates (crt.sh)",
        description=(
            "Searches Certificate Transparency logs, through crt.sh, for recent certificates "
            "naming anything that contains the domain's name (“example” for "
            "example.org), and adds the other domains they name as lookalikes. A shared word "
            "is a weak lead: check each one. crt.sh is slow for such searches and often "
            "times out; try again later if it does."
        ),
        input_types=frozenset({D}),
        output_entity_types=frozenset({D}),
        output_relationship_types=frozenset({RelationType.LOOKALIKE_OF}),
        mode=Mode.PASSIVE,
        sensitivity=Sensitivity.INFRASTRUCTURE,
        network=True,
        rate_limit=RateLimit(requests=1, period_seconds=3),
        timeout_seconds=TIMEOUT_SECONDS,
        cache_ttl_seconds=24 * 3600,
        homepage="https://crt.sh/",
        # Sharing a word says little about who is behind a name.
        default_admiralty="C3",
        default_confidence=0.4,
        # Other people's domains: never expand from them automatically.
        pivots=False,
    )

    def __init__(
        self,
        *,
        http: httpx.AsyncClient | None = None,
        sleep: Sleep = asyncio.sleep,
        clock: Clock = time.monotonic,
        now: Now = _now,
    ) -> None:
        """``http``, ``sleep``, ``clock`` and ``now`` replace the real ones in tests."""
        self._http = http
        self._sleep = sleep
        self._clock = clock
        self._now = now

    async def run(self, ctx: ShuttleContext, entity: EntityInput) -> AsyncIterator[Finding]:
        try:
            domain = registrable_domain(entity.value)
        except NormalizationError:
            domain = None
        if domain is None:
            raise InputRefusedError(RefusalReason.NOT_REGISTRABLE)
        keyword = lookalike_keyword(domain)
        if keyword is None:
            ctx.note(NOTE_NO_KEYWORD.format(domain=domain))
            return
        if domain != entity.value:
            ctx.note(NOTE_REGISTRABLE.format(domain=domain))
        ctx.note(NOTE_KEYWORD.format(keyword=keyword))
        client = CrtShClient(
            self._http or ctx.http,
            sleep=self._sleep,
            clock=self._clock,
            deadline=self._clock() + SEARCH_BUDGET_SECONDS,
            before_request=ctx.raise_if_cancelled,
        )
        ctx.progress(f"Searching certificates for names containing “{keyword}”...")
        try:
            rows = await client.search(
                f"%{keyword}%", exclude_expired=True, request_timeout=KEYWORD_SEARCH_TIMEOUT
            )
        except ResultTooLargeError as error:
            raise ShuttleFailedError(FailureReason.RESULT_TOO_LARGE) from error
        except InvalidResponseError as error:
            raise ShuttleFailedError(FailureReason.SOURCE_INVALID_RESPONSE) from error
        except SourceUnavailableError as error:
            raise ShuttleFailedError(FailureReason.SOURCE_UNAVAILABLE) from error
        entries, _malformed = parse_entries(rows)
        since = self._now() - timedelta(days=LOOKBACK_DAYS)
        recent = sorted(
            (entry for entry in entries if entry.not_before >= since),
            key=lambda entry: entry.not_before,
            reverse=True,
        )
        dropped: Counter[DropReason] = Counter()
        # Registrable lookalike → (a name naming it, when its certificate was issued).
        found: dict[str, tuple[str, datetime]] = {}
        for entry in recent:
            for raw in entry.identities():
                name = normalize_name(raw)
                if isinstance(name, DropReason):
                    dropped[name] += 1
                    continue
                if keyword not in name or in_scope(name, domain):
                    continue
                try:
                    lookalike = registrable_domain(name)
                except NormalizationError:
                    lookalike = None
                if lookalike is None or lookalike == domain:
                    continue
                found.setdefault(lookalike, (name, entry.not_before))
        ctx.note(NOTE_SUMMARY.format(certificates=len(recent), found=len(found), domain=domain))
        if dropped:
            details = ", ".join(
                f"{count:,} {DROP_LABELS[reason]}" for reason, count in dropped.most_common()
            )
            ctx.note(NOTE_DROPPED.format(total=sum(dropped.values()), details=details))
        kept = list(found.items())
        if len(kept) > MAX_LOOKALIKES:
            ctx.note(NOTE_CAPPED.format(kept=MAX_LOOKALIKES, found=len(kept)))
            kept = kept[:MAX_LOOKALIKES]
        target = EntityRef(type=D, value=domain)
        for lookalike, (name, issued) in kept:
            yield EntityFinding(type=D, value=lookalike)
            yield RelationshipFinding(
                type=RelationType.LOOKALIKE_OF,
                source=EntityRef(type=D, value=lookalike),
                target=target,
                note=LOOKALIKE_NOTE.format(
                    date=issued.date().isoformat(), name=name, keyword=keyword
                ),
            )


__all__ = [
    "LOOKBACK_DAYS",
    "MAX_LOOKALIKES",
    "CrtShKeywordShuttle",
]
