# Overview

How Nightloom is put together: its services, the choices behind them, and the rules every part follows. The other pages in [this folder](README.md) go into each part.

## Components

```mermaid
flowchart LR
    web["web<br/>React + Vite + Sigma.js"] -->|HTTPS / JSON| api["api<br/>FastAPI"]

    api --> pg[("PostgreSQL<br/>users, cases, jobs, audit log")]
    api --> neo[("Neo4j<br/>investigation graph")]
    api --> s3[("S3 object storage<br/>SeaweedFS by default<br/>evidence files")]
    api -->|enqueue jobs| valkey[("Valkey<br/>broker + cache")]
    api --> llm["LLM providers<br/>via LiteLLM"]

    valkey -->|consume jobs| worker["worker<br/>Celery"]
    worker --> shuttles["Shuttles<br/>(plugins)"]
    shuttles -->|public sources| internet(("Public data<br/>sources"))
    worker -->|entities + edges| neo
    worker -->|evidence| s3
    worker -->|job status| pg
```

| Component | Role |
| --- | --- |
| `apps/web` | React UI: graph view, case management, provenance panel |
| `apps/api` | FastAPI: auth, cases, graph queries, job submission, AI endpoints |
| `apps/worker` | Celery worker that runs Shuttle jobs (see [Jobs](jobs.md#jobs-and-the-worker)) and releases (and expands) profile runs |
| `packages/core` | Shared entity model (`nightloom-core`): entity types, canonical keys, relationship allow-list, provenance |
| `packages/sdk` | Shuttle SDK (`nightloom-sdk`): the [Shuttle contract](shuttles.md#shuttle-contract), the guarded HTTP client, the registry, test helpers |
| `shuttles/` | Built-in Shuttles, one package each: `registrable-domain` (no network), [`dns`](built-in-shuttles.md#the-dns-shuttle) and [`reverse-dns`](built-in-shuttles.md#the-reverse-dns-shuttle) (one package), [`crtsh`](built-in-shuttles.md#the-crtsh-shuttle), [`rdap`](built-in-shuttles.md#the-rdap-shuttle), [`ripestat`](built-in-shuttles.md#the-ripestat-shuttle), [`internetdb`](built-in-shuttles.md#the-internetdb-shuttle), [`gleif`](built-in-shuttles.md#the-gleif-shuttle), [`wikidata`](built-in-shuttles.md#the-wikidata-shuttle), [`hibp-breaches` and `hibp-account`](built-in-shuttles.md#the-have-i-been-pwned-shuttles), [`github-repos`, `github-commits`, `github-secrets` and `github-user`](built-in-shuttles.md#the-github-shuttles), [`gravatar`](built-in-shuttles.md#the-gravatar-shuttle), [`username-presence`](built-in-shuttles.md#the-username-presence-shuttle) and [`wayback`](built-in-shuttles.md#the-wayback-shuttle) |
| PostgreSQL | Users, cases, jobs, audit log, encrypted API keys |
| Neo4j | Entities and relationships |
| Valkey (Redis-compatible) | Celery broker, rate-limit counters, result cache |
| S3-compatible object storage (SeaweedFS by default) | Evidence files (screenshots, raw responses, documents) |

## Infrastructure choices

The local stack is defined in [`deploy/compose.yaml`](../../deploy/compose.yaml) (see [Running the stack](../../CONTRIBUTING.md#running-the-stack)).

- **Object storage is accessed only through the S3 API**, so any S3-compatible service works. The stack ships [SeaweedFS](https://github.com/seaweedfs/seaweedfs) (Apache-2.0) as the default. MinIO was the original plan, but its community edition no longer publishes Docker images and has been archived.
- **Valkey instead of Redis.** [Valkey](https://valkey.io/) is a BSD-licensed, Redis-compatible fork. Redis itself is no longer under a permissive open-source license. Clients talk the Redis protocol, so standard Redis libraries work unchanged.
- **Neo4j Community Edition** (GPLv3) runs as a separate server that Nightloom talks to over Bolt. It is not bundled into Nightloom's code.

## Health and readiness

The API creates its clients (async SQLAlchemy engine, Neo4j driver, Valkey client, S3 client) in the FastAPI lifespan, but none of them connects at startup. The API therefore always starts, even when every dependency is down.

| Endpoint | Kind | Behaviour |
| --- | --- | --- |
| `GET /api/v1/health` | Liveness | Always `200` while the process is serving requests. Never touches a dependency. |
| `GET /api/v1/ready` | Readiness | Pings PostgreSQL (`SELECT 1`), Neo4j (`RETURN 1`), Valkey (`PING`) and object storage (`HeadBucket` on the evidence bucket) concurrently, each limited to `NIGHTLOOM_DEPENDENCY_TIMEOUT_SECONDS` (default 2). `200` when all pass, `503` otherwise. |

The readiness body reports `ok`, `latency_ms` and a short `error` for each dependency. Errors are redacted before they are returned or logged: they never include credentials or connection URLs. Use `/health` for container restarts and `/ready` for traffic routing and monitoring.

## Request IDs

Every request gets an ID that ties together the API's log lines, its audit events and the response. A pure-ASGI middleware ([`request_id.py`](../../apps/api/src/nightloom_api/request_id.py); not `BaseHTTPMiddleware`, which runs the app in another task and buffers responses) accepts an incoming `X-Request-ID` only if it matches `^[A-Za-z0-9._-]{8,64}$` and otherwise generates a UUID4. The ID lives in a context variable for the duration of the request, a logging filter adds it to every log record (`... name [request-id]: message`), and the response returns it in `X-Request-ID`. In the Compose stack nginx applies the same rule: it forwards a valid client ID, or its own random `$request_id` instead, and writes the ID into its access log, so nginx, the API and the audit log all show the same value.

## Migrations

The PostgreSQL schema is managed by [Alembic](https://alembic.sqlalchemy.org/) in [`apps/api/alembic/`](../../apps/api/alembic/). ORM models derive from `nightloom_api.infra.db.Base`, whose metadata has an explicit naming convention, so constraint and index names are stable across autogenerated revisions. The history starts at an empty `0001_baseline` revision; `0002_users_sessions` adds the `users` and `sessions` tables and the `user_role` enum; `0003_audit_events` adds the [audit log](access.md#audit-log) and its append-only trigger; `0004_cases` adds [`cases` and `case_members`](access.md#cases) with their enums (and intentionally no foreign key from `audit_events.case_id`); `0005_jobs` adds [`jobs`](jobs.md#jobs-and-the-worker) and the `job_status` enum; `0006_must_change_password` adds `users.must_change_password` (see [Temporary passwords](access.md#temporary-passwords-and-the-forced-change)); `0007_graph_layouts` adds [`graph_layouts`](access.md#personal-layouts); `0008_saved_views` adds [`saved_views`](access.md#saved-views); later revisions are named in the sections they belong to (`0022_evidence_custody` adds [evidence and its chain of custody](evidence.md#evidence-and-chain-of-custody)). In the Compose stack, a one-shot `migrate` service runs `alembic upgrade head` and then applies the [Neo4j schema](data-model.md#per-case-graphs) (`python -m nightloom_api.graph.schema apply`) before the API starts; `make migrate` runs it again.

## Guardrails

Collection rules, gated Shuttles, audit logging, PII redaction and data retention are defined in [ETHICS.md](../../ETHICS.md). They are design requirements, not optional features.
