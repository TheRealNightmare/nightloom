"""Handing jobs to the worker through Celery on Valkey.

The API only *sends* tasks; the worker (``apps/worker``) builds its Celery app
with the same :func:`create_celery` and defines the task. Tasks carry nothing
but the job's ID: everything else is read from PostgreSQL when the job runs,
so a message on the broker never holds case data or secrets.

Only JSON is accepted (never pickle), tasks are acknowledged after they ran
(``acks_late``) and a worker takes one task at a time.
"""

import uuid
from functools import partial
from typing import Any, Protocol

import anyio.to_thread
from celery import Celery
from fastapi import Request

from nightloom_api.config import Settings
from nightloom_api.jobs.deadlines import (
    HARD_LIMIT_MARGIN_SECONDS,
    SOFT_LIMIT_MARGIN_SECONDS,
    time_limits,
)
from nightloom_sdk.meta import MAX_TIMEOUT_SECONDS

TASK_NAME = "nightloom.run_job"
# Looks for an ownership verification's proof (see nightloom_api.ownership).
CHECK_TASK_NAME = "nightloom.check_ownership"
# Seconds a check may take, at most (DNS and one HTTPS request, with retries).
CHECK_SOFT_LIMIT_SECONDS = 60
CHECK_HARD_LIMIT_SECONDS = 90
# Testing a user's AI provider (listing its models): see nightloom_worker.ai.
AI_TEST_TASK_NAME = "nightloom.test_ai_provider"
AI_TEST_SOFT_LIMIT_SECONDS = 60
AI_TEST_HARD_LIMIT_SECONDS = 90
# Writing an AI case summary: reading the graph and one request to the provider.
AI_SUMMARY_TASK_NAME = "nightloom.summarize_case"
AI_SUMMARY_SOFT_LIMIT_SECONDS = 240
AI_SUMMARY_HARD_LIMIT_SECONDS = 300
# Answering a question to the AI agent: reading the graph and one request to the provider.
AI_AGENT_TASK_NAME = "nightloom.agent_reply"
AI_AGENT_SOFT_LIMIT_SECONDS = 240
AI_AGENT_HARD_LIMIT_SECONDS = 300
# Finding names in pasted text with the member's AI provider.
AI_EXTRACTION_TASK_NAME = "nightloom.extract_entities"
AI_EXTRACTION_SOFT_LIMIT_SECONDS = 240
AI_EXTRACTION_HARD_LIMIT_SECONDS = 300
# Pushing a case to a MISP server (builds the event, then one or two requests),
# and testing a MISP server's connection.
MISP_PUSH_TASK_NAME = "nightloom.push_misp"
MISP_PUSH_SOFT_LIMIT_SECONDS = 540
MISP_PUSH_HARD_LIMIT_SECONDS = 600
MISP_TEST_TASK_NAME = "nightloom.test_misp_server"
MISP_TEST_SOFT_LIMIT_SECONDS = 60
MISP_TEST_HARD_LIMIT_SECONDS = 90
# The same for OpenCTI (builds the STIX bundle, then one upload).
OPENCTI_PUSH_TASK_NAME = "nightloom.push_opencti"
OPENCTI_TEST_TASK_NAME = "nightloom.test_opencti_server"
# Reading the community Shuttle registry index (one small download).
SHUTTLE_INDEX_TASK_NAME = "nightloom.fetch_shuttle_index"
SHUTTLE_INDEX_SOFT_LIMIT_SECONDS = 60
SHUTTLE_INDEX_HARD_LIMIT_SECONDS = 90
QUEUE_NAME = "shuttles"
# The broker re-delivers a task not acknowledged within this time. It must be
# longer than any task can run, or a long job would run twice.
VISIBILITY_TIMEOUT_SECONDS = 3600


def celery_config(settings: Settings) -> dict[str, Any]:
    url = settings.valkey_url.get_secret_value()
    default_soft, default_hard = time_limits(MAX_TIMEOUT_SECONDS)
    return {
        "broker_url": url,
        "result_backend": url,
        "task_serializer": "json",
        "result_serializer": "json",
        "accept_content": ["json"],
        "result_accept_content": ["json"],
        "task_acks_late": True,
        "task_reject_on_worker_lost": True,
        "worker_prefetch_multiplier": 1,
        "task_default_queue": QUEUE_NAME,
        # Job state lives in PostgreSQL; nothing reads Celery results.
        "task_ignore_result": True,
        "task_soft_time_limit": default_soft,
        "task_time_limit": default_hard,
        "broker_connection_retry_on_startup": True,
        "broker_transport_options": {"visibility_timeout": VISIBILITY_TIMEOUT_SECONDS},
        "worker_hijack_root_logger": False,
        "worker_send_task_events": False,
        "enable_utc": True,
    }


def create_celery(settings: Settings, name: str = "nightloom") -> Celery:
    """A Celery app configured for Nightloom. Connects lazily, on first use."""
    app = Celery(name, set_as_current=False)
    app.conf.update(celery_config(settings))
    return app


class JobQueue(Protocol):
    async def enqueue(self, job_id: uuid.UUID, *, timeout_seconds: int) -> None:
        """Hand the (committed) job to the worker."""

    async def enqueue_check(self, verification_id: uuid.UUID) -> None:
        """Ask the worker to look for an ownership verification's proof."""

    async def enqueue_ai_test(self, provider_id: uuid.UUID) -> None:
        """Ask the worker to test a user's AI provider."""

    async def enqueue_ai_summary(self, summary_id: uuid.UUID) -> None:
        """Ask the worker to write an AI case summary."""

    async def enqueue_ai_agent(self, message_id: uuid.UUID) -> None:
        """Ask the worker to answer a question to the AI agent."""

    async def enqueue_ai_extraction(self, extraction_id: uuid.UUID) -> None:
        """Ask the worker to find names in pasted text with the member's AI provider."""

    async def enqueue_misp_push(self, push_id: uuid.UUID) -> None:
        """Ask the worker to push a case to a MISP server."""

    async def enqueue_misp_test(self, server_id: uuid.UUID) -> None:
        """Ask the worker to test a MISP server's connection."""

    async def enqueue_opencti_push(self, push_id: uuid.UUID) -> None:
        """Ask the worker to push a case to an OpenCTI server."""

    async def enqueue_opencti_test(self, server_id: uuid.UUID) -> None:
        """Ask the worker to test an OpenCTI server's connection."""

    async def enqueue_shuttle_index(self) -> None:
        """Ask the worker to read the community Shuttle registry index."""

    def close(self) -> None:
        """Release connections."""


class CeleryJobQueue:
    """Sends ``run_job`` tasks. The blocking broker call runs in a worker thread."""

    def __init__(self, settings: Settings) -> None:
        self._app = create_celery(settings, name="nightloom-api")

    async def enqueue(self, job_id: uuid.UUID, *, timeout_seconds: int) -> None:
        soft, hard = time_limits(timeout_seconds)
        send = partial(
            self._app.send_task,
            TASK_NAME,
            args=[str(job_id)],
            task_id=str(job_id),
            queue=QUEUE_NAME,
            soft_time_limit=soft,
            time_limit=hard,
            retry=True,
            retry_policy={"max_retries": 2, "interval_start": 0.2, "interval_step": 0.5},
        )
        await anyio.to_thread.run_sync(send)

    async def enqueue_check(self, verification_id: uuid.UUID) -> None:
        send = partial(
            self._app.send_task,
            CHECK_TASK_NAME,
            args=[str(verification_id)],
            queue=QUEUE_NAME,
            soft_time_limit=CHECK_SOFT_LIMIT_SECONDS,
            time_limit=CHECK_HARD_LIMIT_SECONDS,
            retry=True,
            retry_policy={"max_retries": 2, "interval_start": 0.2, "interval_step": 0.5},
        )
        await anyio.to_thread.run_sync(send)

    async def enqueue_ai_test(self, provider_id: uuid.UUID) -> None:
        send = partial(
            self._app.send_task,
            AI_TEST_TASK_NAME,
            args=[str(provider_id)],
            queue=QUEUE_NAME,
            soft_time_limit=AI_TEST_SOFT_LIMIT_SECONDS,
            time_limit=AI_TEST_HARD_LIMIT_SECONDS,
            retry=True,
            retry_policy={"max_retries": 2, "interval_start": 0.2, "interval_step": 0.5},
        )
        await anyio.to_thread.run_sync(send)

    async def enqueue_ai_summary(self, summary_id: uuid.UUID) -> None:
        send = partial(
            self._app.send_task,
            AI_SUMMARY_TASK_NAME,
            args=[str(summary_id)],
            queue=QUEUE_NAME,
            soft_time_limit=AI_SUMMARY_SOFT_LIMIT_SECONDS,
            time_limit=AI_SUMMARY_HARD_LIMIT_SECONDS,
            retry=True,
            retry_policy={"max_retries": 2, "interval_start": 0.2, "interval_step": 0.5},
        )
        await anyio.to_thread.run_sync(send)

    async def enqueue_ai_agent(self, message_id: uuid.UUID) -> None:
        send = partial(
            self._app.send_task,
            AI_AGENT_TASK_NAME,
            args=[str(message_id)],
            queue=QUEUE_NAME,
            soft_time_limit=AI_AGENT_SOFT_LIMIT_SECONDS,
            time_limit=AI_AGENT_HARD_LIMIT_SECONDS,
            retry=True,
            retry_policy={"max_retries": 2, "interval_start": 0.2, "interval_step": 0.5},
        )
        await anyio.to_thread.run_sync(send)

    async def enqueue_ai_extraction(self, extraction_id: uuid.UUID) -> None:
        send = partial(
            self._app.send_task,
            AI_EXTRACTION_TASK_NAME,
            args=[str(extraction_id)],
            queue=QUEUE_NAME,
            soft_time_limit=AI_EXTRACTION_SOFT_LIMIT_SECONDS,
            time_limit=AI_EXTRACTION_HARD_LIMIT_SECONDS,
            retry=True,
            retry_policy={"max_retries": 2, "interval_start": 0.2, "interval_step": 0.5},
        )
        await anyio.to_thread.run_sync(send)

    async def _send(self, name: str, item_id: uuid.UUID, soft: int, hard: int) -> None:
        send = partial(
            self._app.send_task,
            name,
            args=[str(item_id)],
            queue=QUEUE_NAME,
            soft_time_limit=soft,
            time_limit=hard,
            retry=True,
            retry_policy={"max_retries": 2, "interval_start": 0.2, "interval_step": 0.5},
        )
        await anyio.to_thread.run_sync(send)

    async def enqueue_misp_push(self, push_id: uuid.UUID) -> None:
        await self._send(
            MISP_PUSH_TASK_NAME, push_id, MISP_PUSH_SOFT_LIMIT_SECONDS, MISP_PUSH_HARD_LIMIT_SECONDS
        )

    async def enqueue_misp_test(self, server_id: uuid.UUID) -> None:
        await self._send(
            MISP_TEST_TASK_NAME,
            server_id,
            MISP_TEST_SOFT_LIMIT_SECONDS,
            MISP_TEST_HARD_LIMIT_SECONDS,
        )

    async def enqueue_opencti_push(self, push_id: uuid.UUID) -> None:
        soft, hard = MISP_PUSH_SOFT_LIMIT_SECONDS, MISP_PUSH_HARD_LIMIT_SECONDS
        await self._send(OPENCTI_PUSH_TASK_NAME, push_id, soft, hard)

    async def enqueue_shuttle_index(self) -> None:
        send = partial(
            self._app.send_task,
            SHUTTLE_INDEX_TASK_NAME,
            args=[],
            queue=QUEUE_NAME,
            soft_time_limit=SHUTTLE_INDEX_SOFT_LIMIT_SECONDS,
            time_limit=SHUTTLE_INDEX_HARD_LIMIT_SECONDS,
            retry=True,
            retry_policy={"max_retries": 2, "interval_start": 0.2, "interval_step": 0.5},
        )
        await anyio.to_thread.run_sync(send)

    async def enqueue_opencti_test(self, server_id: uuid.UUID) -> None:
        soft, hard = MISP_TEST_SOFT_LIMIT_SECONDS, MISP_TEST_HARD_LIMIT_SECONDS
        await self._send(OPENCTI_TEST_TASK_NAME, server_id, soft, hard)

    def close(self) -> None:
        self._app.close()


def get_job_queue(request: Request) -> JobQueue:
    """FastAPI dependency: the process-wide job queue (overridden in tests)."""
    queue: JobQueue = request.app.state.job_queue
    return queue


__all__ = [
    "AI_AGENT_HARD_LIMIT_SECONDS",
    "AI_AGENT_SOFT_LIMIT_SECONDS",
    "AI_AGENT_TASK_NAME",
    "AI_EXTRACTION_HARD_LIMIT_SECONDS",
    "AI_EXTRACTION_SOFT_LIMIT_SECONDS",
    "AI_EXTRACTION_TASK_NAME",
    "AI_SUMMARY_HARD_LIMIT_SECONDS",
    "AI_SUMMARY_SOFT_LIMIT_SECONDS",
    "AI_SUMMARY_TASK_NAME",
    "AI_TEST_HARD_LIMIT_SECONDS",
    "AI_TEST_SOFT_LIMIT_SECONDS",
    "AI_TEST_TASK_NAME",
    "CHECK_HARD_LIMIT_SECONDS",
    "CHECK_SOFT_LIMIT_SECONDS",
    "CHECK_TASK_NAME",
    "HARD_LIMIT_MARGIN_SECONDS",
    "QUEUE_NAME",
    "SOFT_LIMIT_MARGIN_SECONDS",
    "TASK_NAME",
    "CeleryJobQueue",
    "JobQueue",
    "celery_config",
    "create_celery",
    "get_job_queue",
    "time_limits",
]
