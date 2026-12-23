# Architecture (moved)

This page was split into [docs/architecture/](architecture/README.md), one page per topic. Links to its old sections land below; each points to where the section is now.

## Overview

- <a id="components"></a>[Components](architecture/overview.md#components)
- <a id="infrastructure-choices"></a>[Infrastructure choices](architecture/overview.md#infrastructure-choices)
- <a id="health-and-readiness"></a>[Health and readiness](architecture/overview.md#health-and-readiness)
- <a id="request-ids"></a>[Request IDs](architecture/overview.md#request-ids)
- <a id="migrations"></a>[Migrations](architecture/overview.md#migrations)
- <a id="guardrails"></a>[Guardrails](architecture/overview.md#guardrails)

## Web UI

- <a id="web-ui"></a>[Web UI](architecture/web-ui.md#web-ui)
- <a id="graph-view"></a>[Graph view](architecture/web-ui.md#graph-view)
- <a id="3d-view"></a>[3D view](architecture/web-ui.md#3d-view)

## Accounts, cases and the audit log

- <a id="authentication"></a>[Authentication](architecture/access.md#authentication)
- <a id="temporary-passwords-and-the-forced-change"></a>[Temporary passwords and the forced change](architecture/access.md#temporary-passwords-and-the-forced-change)
- <a id="web-authentication-flow"></a>[Web authentication flow](architecture/access.md#web-authentication-flow)
- <a id="audit-log"></a>[Audit log](architecture/access.md#audit-log)
- <a id="cases"></a>[Cases](architecture/access.md#cases)
- <a id="personal-layouts"></a>[Personal layouts](architecture/access.md#personal-layouts)
- <a id="saved-views"></a>[Saved views](architecture/access.md#saved-views)

## Data model

- <a id="data-model"></a>[Data model](architecture/data-model.md#data-model)
- <a id="entity-types"></a>[Entity types](architecture/data-model.md#entity-types)
- <a id="canonical-keys"></a>[Canonical keys](architecture/data-model.md#canonical-keys)
- <a id="relationships"></a>[Relationships](architecture/data-model.md#relationships)
- <a id="provenance"></a>[Provenance](architecture/data-model.md#provenance)
- <a id="per-case-graphs"></a>[Per-case graphs](architecture/data-model.md#per-case-graphs)
- <a id="schema-endpoint"></a>[Schema endpoint](architecture/data-model.md#schema-endpoint)
- <a id="change-log"></a>[Change log](architecture/data-model.md#change-log)

## Exports and imports

- <a id="exports"></a>[Exports](architecture/import-export.md#exports)
- <a id="stix-21"></a>[STIX 2.1](architecture/import-export.md#stix-21)
- <a id="misp-events"></a>[MISP events](architecture/import-export.md#misp-events)
- <a id="pdf-case-reports"></a>[PDF case reports](architecture/import-export.md#pdf-case-reports)
- <a id="importing-stix"></a>[Importing STIX](architecture/import-export.md#importing-stix)

## Shuttles

- <a id="shuttle-contract"></a>[Shuttle contract](architecture/shuttles.md#shuttle-contract)
- <a id="metadata"></a>[Metadata](architecture/shuttles.md#metadata)
- <a id="findings"></a>[Findings](architecture/shuttles.md#findings)
- <a id="context"></a>[Context](architecture/shuttles.md#context)
- <a id="the-guarded-http-client"></a>[The guarded HTTP client](architecture/shuttles.md#the-guarded-http-client)
- <a id="registry"></a>[Registry](architecture/shuttles.md#registry)
- <a id="website-visits"></a>[Website visits](architecture/shuttles.md#website-visits)
- <a id="third-party-shuttles"></a>[Third-party Shuttles](architecture/shuttles.md#third-party-shuttles)

## Built-in Shuttles

- <a id="the-dns-shuttle"></a>[The DNS Shuttle](architecture/built-in-shuttles.md#the-dns-shuttle)
- <a id="the-reverse-dns-shuttle"></a>[The reverse DNS Shuttle](architecture/built-in-shuttles.md#the-reverse-dns-shuttle)
- <a id="the-typosquat-shuttle"></a>[The typosquat Shuttle](architecture/built-in-shuttles.md#the-typosquat-shuttle)
- <a id="the-crtsh-shuttle"></a>[The crt.sh Shuttle](architecture/built-in-shuttles.md#the-crtsh-shuttle)
- <a id="the-rdap-shuttle"></a>[The RDAP Shuttle](architecture/built-in-shuttles.md#the-rdap-shuttle)
- <a id="the-ripestat-shuttle"></a>[The RIPEstat Shuttle](architecture/built-in-shuttles.md#the-ripestat-shuttle)
- <a id="the-internetdb-shuttle"></a>[The InternetDB Shuttle](architecture/built-in-shuttles.md#the-internetdb-shuttle)
- <a id="the-gleif-shuttle"></a>[The GLEIF Shuttle](architecture/built-in-shuttles.md#the-gleif-shuttle)
- <a id="the-wikidata-shuttle"></a>[The Wikidata Shuttle](architecture/built-in-shuttles.md#the-wikidata-shuttle)
- <a id="the-have-i-been-pwned-shuttles"></a>[The Have I Been Pwned Shuttles](architecture/built-in-shuttles.md#the-have-i-been-pwned-shuttles)
- <a id="the-github-shuttles"></a>[The GitHub Shuttles](architecture/built-in-shuttles.md#the-github-shuttles)
- <a id="the-gravatar-shuttle"></a>[The Gravatar Shuttle](architecture/built-in-shuttles.md#the-gravatar-shuttle)
- <a id="the-username-presence-shuttle"></a>[The username presence Shuttle](architecture/built-in-shuttles.md#the-username-presence-shuttle)
- <a id="the-wayback-shuttle"></a>[The Wayback Shuttle](architecture/built-in-shuttles.md#the-wayback-shuttle)
- <a id="the-screenshot-shuttle"></a>[The screenshot Shuttle](architecture/built-in-shuttles.md#the-screenshot-shuttle)
- <a id="the-active-shuttles"></a>[The active Shuttles](architecture/built-in-shuttles.md#the-active-shuttles)

## Jobs and automation

- <a id="jobs-and-the-worker"></a>[Jobs and the worker](architecture/jobs.md#jobs-and-the-worker)
- <a id="deadlines-every-job-ends"></a>[Deadlines: every job ends](architecture/jobs.md#deadlines-every-job-ends)
- <a id="the-result-cache"></a>[The result cache](architecture/jobs.md#the-result-cache)
- <a id="scan-profiles-and-runs"></a>[Scan profiles and runs](architecture/jobs.md#scan-profiles-and-runs)
- <a id="auto-pivot"></a>[Auto-pivot](architecture/jobs.md#auto-pivot)
- <a id="patterns"></a>[Patterns](architecture/jobs.md#patterns)
- <a id="ownership-verification"></a>[Ownership verification](architecture/jobs.md#ownership-verification)
- <a id="scheduled-monitoring"></a>[Scheduled monitoring](architecture/jobs.md#scheduled-monitoring)
- <a id="certificate-transparency-monitoring"></a>[Certificate Transparency monitoring](architecture/jobs.md#certificate-transparency-monitoring)

## Integrations

- <a id="webhooks"></a>[Webhooks](architecture/integrations.md#webhooks)
- <a id="pushing-to-misp"></a>[Pushing to MISP](architecture/integrations.md#pushing-to-misp)
- <a id="pushing-to-opencti"></a>[Pushing to OpenCTI](architecture/integrations.md#pushing-to-opencti)

## Collaboration

- <a id="comments-and-mentions"></a>[Comments and mentions](architecture/collaboration.md#comments-and-mentions)
- <a id="browser-extension-and-api-tokens"></a>[Browser extension and API tokens](architecture/collaboration.md#browser-extension-and-api-tokens)
- <a id="live-updates-and-presence"></a>[Live updates and presence](architecture/collaboration.md#live-updates-and-presence)

## AI

- <a id="ai-providers"></a>[AI providers](architecture/ai.md#ai-providers)
- <a id="ai-case-summaries"></a>[AI case summaries](architecture/ai.md#ai-case-summaries)
- <a id="the-ai-agent"></a>[The AI agent](architecture/ai.md#the-ai-agent)
- <a id="finding-entities-in-text"></a>[Finding entities in text](architecture/ai.md#finding-entities-in-text)
- <a id="ai-layer"></a>[AI layer](architecture/ai.md#not-built-yet)

## Evidence and chain of custody

- <a id="evidence-and-chain-of-custody"></a>[Evidence and chain of custody](architecture/evidence.md#evidence-and-chain-of-custody)
