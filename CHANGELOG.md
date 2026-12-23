# Changelog

All notable changes to Nightloom are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
How releases are cut is described in [docs/RELEASING.md](docs/RELEASING.md).

## [Unreleased]

## [0.8.0] - 2026-12-23

Community. Nightloom becomes a place to work together: members comment on entities and mention each other, see who else has a case open, and watch the graph change as others and Shuttles add to it. Cases can be pushed to OpenCTI as well as MISP, a browser extension sends the page you are on to a case, and Shuttles written outside Nightloom can be installed and listed in a community index, each staying off until an admin enables it.

### Added

- Push to OpenCTI: admins connect OpenCTI servers (*Admin → OpenCTI*: address, API token kept encrypted with `NIGHTLOOM_AI_SECRET`, certificate check, a connection test), and case owners push a case to one of them (*Settings → Send to OpenCTI*). The pushed bundle is the STIX 2.1 export, with its redaction (person data only with a reason), limits and audit trail (`case.push`, now with `platform`); Nightloom uploads it to OpenCTI's file import, where its STIX import connector reads it. STIX IDs stay the same between pushes, so OpenCTI updates the same objects, and redacted entities keep their pseudonyms. `/api/v1/admin/opencti-servers` and `/api/v1/cases/{id}/opencti-pushes`; audit events `opencti_server.create`, `opencti_server.update` and `opencti_server.delete`; database migration `0027_opencti_servers`.

- Comments on entities: the entity side panel has a *Comments* section where editors and owners start threads, reply, resolve and reopen them, and edit or delete their own comments (owners delete any); viewers read them. Type `@` to mention a member of the case; mentions collect in a new *Mentions* page (in the user menu, with an unread count), each linked to its entity. Comments are plain text, stay with the case and are never exported or pushed; they are deleted with their entity or the case. `/api/v1/cases/{id}/comments`, `/api/v1/cases/{id}/comment-threads/{thread}/resolve` and `/reopen`, `/api/v1/mentions`; audit events `comment.create`, `comment.update`, `comment.delete`, `comment_thread.resolve` and `comment_thread.reopen` (never the text); database migration `0028_comments`.

- Live updates and presence: an open case's header shows who else has it open (*Also here*), and what other members or Shuttles add, remove or comment appears without reloading: the graph reloads, an entity's comments refresh, and the mentions count in the user menu updates at once. One server-sent events stream per tab, `/api/v1/live` (members only for a case's events), fed through Valkey pub/sub by the API and the worker. Events say only what kind of thing changed; pages reload it through the usual permission-checked requests. Presence is kept in Valkey for at most 90 seconds and is never stored or audited. If you run your own proxy in front of Nightloom, let it stream `text/event-stream` without buffering (see DEPLOYMENT).
- Browser extension (`apps/extension`, Chrome, Edge, Brave and Firefox 128+): send the page you are on to a case: its domain (or IP address) and its address without the query string, entities found in selected text (you tick which to add), and a screenshot kept as evidence with its custody record. It signs in with a personal API token, created on the new *API tokens* page in the account menu: shown once, kept as a hash, expiring after 30, 90 or 365 days, at most 10 per user, and accepted only for listing cases, adding entities, finding entities in text and keeping evidence. Audit and custody records name the token used. `/api/v1/api-tokens`; audit events `api_token.create` and `api_token.delete`; database migration `0029_api_tokens`. `make extension-zip` builds the extension; CI uploads it as an artifact.
- Third-party Shuttles and the Shuttle registry: *Admin → Shuttles* lists Shuttles installed from packages Nightloom does not ship, and keeps each one off (not listed, not runnable, not planned by profiles or patterns) until an admin enables it with a reason. The approval is for the installed version, so an upgrade turns the Shuttle off again until it is enabled for the new one. The same page shows the community index, [`registry/index.json`](registry/index.json), a list of third-party Shuttles kept in this repository, with each one's install steps; the worker reads it from `NIGHTLOOM_SHUTTLE_INDEX_URL` when an admin presses *Refresh*, or an admin uploads the file. Authors add their Shuttle with a pull request (see `registry/README.md`). `/api/v1/admin/shuttles`; audit events `shuttle.approve`, `shuttle.revoke` and `shuttle_index.update`; database migration `0030_shuttle_registry`.

### Changed

- `NIGHTLOOM_BACKEND_IMAGE` (optional) swaps the production backend image for one you built on the release with extra Shuttles; `GET /shuttles` lists only Shuttles that may run.
- The API's container gives open requests 5 seconds on shutdown (`--timeout-graceful-shutdown 5`), as live update streams never end by themselves.
- The bundle-size check counts only the stylesheets the measured pages load, not those of pages loaded on demand.
- Updated FastAPI 0.168, idna 3.22 and Playwright 1.66, in the worker and in the browser service, which must match (rebuilt by the next `make up SCREENSHOTS=1` or `make deploy-pull`); Neo4j 2026.11.0 (no data changes).
- Updated images: Valkey 9.2.2, SeaweedFS 4.58, rclone 1.76.1 and cloudflared 2026.12.2 (pulled with the next `make deploy-pull`; no data changes).
- Updated dependencies: httpx 0.29, SQLAlchemy 2.1.10, uvicorn 0.58, pydantic 2.14.4; for the web app sigma 4.1, React Router 8.5.5, Vite 8.4 and the test and lint tools. ESLint 10, TypeScript 7 and `types-aiobotocore` 3 wait for the tools that depend on them (`eslint-plugin-jsx-a11y`, `typescript-eslint`, `aioboto3`).

## [0.7.0] - 2026-12-22

Evidence and interoperability. Files kept with a case now have a hash-chained chain of custody and leave in a bundle that checks itself; cases go out as STIX 2.1, a MISP event or a PDF report for people who don't use Nightloom, and come in from STIX bundles you review first; patterns chain Shuttle runs step by step; and webhooks and MISP pushes tell other tools what a case found. Every way out keeps person data redacted unless a case owner includes it with a reason.

### Added

#### Evidence and chain of custody

- Evidence: a case's *Evidence* tab keeps files with the case: PDF, images, text, CSV, JSON, email (`.eml`), HTML, Word, Excel and OpenDocument, up to 25 MB, each checked by its content as well as its name and named by its SHA-256 (a file is kept once per case). Attach a file to an entity and describe it; images open in the browser, everything else downloads, and Nightloom never opens or runs a file. Editors and owners add files, owners remove them with a reason. `/api/v1/cases/{id}/evidence-items`; audit events `evidence.upload` and `evidence.remove`; database migration `0022_evidence_custody`.
- Chain of custody: every file, screenshots kept by a Shuttle included, has a record of who captured or added it, opened it, attached or described it, checked it and removed it, and when. The log is hash-chained like the audit log and append-only; *Check the file* compares a file with its SHA-256 and *Check the chain* shows whether any event was changed or removed. `/api/v1/cases/{id}/custody`.
- Evidence bundles: owners download a case's evidence as one ZIP (Evidence → *Download evidence bundle…*): every file or the ones they tick, `manifest.json` with each file's SHA-256, source and the result of checking it, the case's whole chain of custody (`custody.jsonl`), `SHA256SUMS`, a README and `verify.py`, which checks the files and recomputes the chain with nothing but Python. The bundle's own SHA-256 is recorded in the chain of custody, so whoever receives it can compare. Counts against the export limit; at most 500 files and 512 MB. `/api/v1/cases/{id}/evidence-bundle`; audit event `evidence.export`.

#### Import and export

- STIX 2.1 export: *Export* now offers a STIX 2.1 bundle for threat-intelligence platforms such as OpenCTI and MISP. Entities become the matching STIX objects (domain names, IP addresses, URLs, email addresses, autonomous systems, certificates, software, user accounts, identities, locations), with a Nightloom extension for the other types and for provenance (first and last seen, sources, confidence, Admiralty rating). Relationships keep their types, a report lists everything, and IDs stay the same between exports so other tools merge rather than duplicate. Person data is redacted by default, as in every export. `format=stix`.
- STIX import: *Import STIX bundle* (under *More* on the graph toolbar) reads a STIX 2.1 or 2.0 bundle from OpenCTI, MISP, another tool or a Nightloom export and shows what it holds: domains, addresses, netblocks, URLs, email addresses, AS numbers, certificates, software, accounts, organizations, people, places, and the plain values in indicator patterns, with the relationships between them, plus what was left out and why. Nothing is added until you tick what to add. Entities are added with the source `import:stix`; a Nightloom export keeps its ratings, anything else is rated F6 ("cannot be judged"). Person-related entities only where the case allows them. Editors and owners; up to 10 MB and 1,000 entities per import. `/api/v1/cases/{id}/stix-imports`; audit event `case.import`; database migration `0023_stix_imports`.
- MISP export: *Export* offers a **MISP event**, ready to import into MISP. Every entity becomes an attribute of the closest MISP type (domains, IP addresses and netblocks, URLs, email addresses, ASNs, certificate fingerprints, services, favicon hashes, Bitcoin addresses and more; `text` where MISP has nothing closer), with first and last seen, a comment with confidence, sources and note, and the Admiralty rating as MISP's `admiralty-scale` tags. No attribute is marked for IDS: these are observations, not detection rules. Relationships are listed in the event's report with links to the attributes. The event stays with your organisation (distribution 0, TLP:AMBER, unpublished), and exporting the same case again updates the event instead of adding another. Person data is redacted like in every export.
- PDF case reports: *Export* offers a **PDF report** for people who don't use Nightloom, such as a manager or a client. It starts with the case's purpose, a few numbers at a glance and the key findings in plain words (exposed secrets, breaches, look-alike domains, expiring certificates, internet-facing services), then the latest AI summary (marked as such), a picture of the most connected part of the graph, a timeline, the evidence with the state of its chain of custody, and an appendix of entities with their ratings. Person data is redacted unless an owner includes it with a reason, like every export; evidence file names are shown only then. Bangla text is shaped properly. `format=pdf`.

#### Patterns

- Patterns: reusable playbooks (user menu → *Patterns*). A pattern has up to five steps; each runs Shuttles on the entities you start it on, on what the previous step found, or on what every earlier step found, optionally only of some types. Three are built in (*Domain to infrastructure*, *Address neighbourhood*, *Organization code exposure*); analysts and admins save their own and can share them with everyone. Run one from *Run a profile or pattern*: each step starts when the one before has finished, and the *Jobs* panel shows which step it is on. Steps after the first never run Shuttles that look for people or visit websites, and never take people they found further. A pattern run plans at most 200 jobs and takes at most 100 entities into a step. `/api/v1/patterns`; audit events `pattern.create`, `pattern.update` and `pattern.delete`; database migration `0024_patterns`.

#### Integrations

- Webhooks: case owners can have Nightloom tell Slack, Discord or any other service when something happens in a case (*Settings → Webhooks*): a new certificate alert, a profile or pattern run that ended, or a scheduled run that found something new. Events carry counts and a link to the case, never the entities themselves. Every request is signed (HMAC-SHA256, `X-Nightloom-Signature`) with a secret shown once; failed deliveries are tried again for about two and a half hours, and a webhook that keeps failing is paused. Up to 5 per case; *Send test* checks one. Webhooks go to public HTTPS addresses only, unless the operator sets `NIGHTLOOM_WEBHOOKS_ALLOW_PRIVATE`; `NIGHTLOOM_PUBLIC_URL` makes the links absolute. `/api/v1/cases/{id}/webhooks`; audit events `webhook.create`, `webhook.update` and `webhook.delete`; database migration `0025_webhooks`.
- Push to MISP: admins connect MISP servers (*Admin → MISP*: address, API key kept encrypted with `NIGHTLOOM_AI_SECRET`, certificate check, a connection test), and case owners push a case to one of them (*Settings → Send to MISP*). The pushed event is the MISP export, with its redaction (person data only with a reason), limits and audit trail (`case.push`); pushing again updates the same event, and redacted attributes keep their pseudonyms between pushes. Each push shows whether it added or updated the event, with a link to it. `/api/v1/admin/misp-servers` and `/api/v1/cases/{id}/misp-pushes`; audit events `misp_server.create`, `misp_server.update`, `misp_server.delete` and `case.push`; database migration `0026_misp_servers`.

### Upgrading from 0.6.0

- Five database migrations run with the `migrate` job as usual: `0022_evidence_custody`, `0023_stix_imports`, `0024_patterns`, `0025_webhooks` and `0026_misp_servers`. Back up first, as always ([Upgrades](docs/DEPLOYMENT.md#upgrades)).
- Two optional settings are new: `NIGHTLOOM_PUBLIC_URL` (the address people open Nightloom at, so links in webhook events are absolute) and `NIGHTLOOM_WEBHOOKS_ALLOW_PRIVATE` (webhooks to plain HTTP and addresses on your own network). Both are passed to the API and the worker by the new Compose files.
- MISP API keys are encrypted with `NIGHTLOOM_AI_SECRET`, like AI keys: if you skipped it for 0.6.0, add it before connecting a MISP server (see the 0.6.0 notes).
- Evidence files are kept in the object storage next to screenshots and are included in `make backup` as before.

### Known limitations

- Pushing a case to OpenCTI over its API is not there yet; export a STIX 2.1 bundle and import it in OpenCTI instead.
- An entity removed from a case after it was pushed to MISP stays in the MISP event; pushes add and update, never delete.
- Webhook events carry counts and a link, never the entities; a STIX or MISP export is the way to hand over the data itself.
- Dependabot alert for Pillow (an `ImageMath` crash, no fixed release yet): Nightloom never calls `ImageMath`, so it is not reachable; Pillow will be updated once a fix is published.

## [0.6.0] - 2026-12-13

The AI analyst. Each user brings their own model provider and key (OpenAI, Anthropic, Gemini and others, or a model server on your own network), and Nightloom puts it to work on a case: a summary of what the case holds, an agent you can ask about it that proposes what to look up next, and a way to find entities in pasted text in any language, Bangla included. Nothing person-related in a case is sent to a provider (text you paste is sent as you pasted it, and only if you ask), nothing an AI proposes runs or is added until you choose it, and a case can be limited to local models.

### Added

#### Your own AI providers

- AI providers: each user adds their own model provider and API key (OpenAI, Anthropic, Google Gemini, Mistral, Groq, DeepSeek, OpenRouter, any other OpenAI-compatible API on a public HTTPS address, or a local model server the operator allows with `NIGHTLOOM_AI_LOCAL_URLS`), tests it (the worker lists its models) and picks a model. Keys are encrypted at rest with AES-256-GCM, bound to their user, never shown again and only decrypted by the worker; nobody else, admins included, sees another user's providers. `/api/v1/me/ai-providers`. Owners can set a case to *local models only* (`ai_local_only`). Database migration `0018_ai_providers`; new setting `NIGHTLOOM_AI_SECRET` (generated by `make secrets`). Nightloom uses its own small clients rather than an LLM gateway package.
- An *AI providers* page in the web app (account menu → *AI providers*): add a provider and test it in one step, see whether each one works and why not, choose a model from the ones it offers, pick a default, replace a key or remove a provider. Case owners get a *Local AI models only* switch in the case's settings.
- AI usage: each request's tokens are recorded per user, feature, case and model; the AI providers page shows *Used this month*. `/api/v1/me/ai-usage`. Database migration `0019_ai_summaries`.

#### AI on a case

*AI* on the Graph tab opens a panel with *Summary* and *Agent*.

- AI case summaries: *AI* → *Summary* on the Graph tab. An editor or owner asks for one with their own provider (their default, or another they pick); the worker sends the case's entities and relationships, but nothing person-related and not the case's title, description or purpose, with their key, and every member sees the result with who asked, the model, and what it rests on. In a case limited to local models only a local model server is offered. A case keeps its newest five summaries. `/api/v1/cases/{id}/ai-summaries`; audit event `ai_summary.create`.
- The AI agent (Graph tab → *AI* → *Agent*): a member's private conversation about the case, with their own provider. It answers from the case's data (nothing person-related, as for summaries) and may propose lookups: passive Shuttles that are not person-related (website visits only where the case allows them) or scan profiles made of them, on entities it was shown. Nothing runs until the member presses *Run*, which starts the ordinary jobs or profile run with all their checks. Every model works the same way, with or without tool calling: the agent answers in one JSON shape, checked before it is shown. `/api/v1/cases/{id}/agent/conversations`; audit event `ai_agent.ask`; database migration `0020_ai_agent`.

#### Finding entities in text

- Find entities in text (Graph tab → *More* → *Find entities in text*, or *Paste text…* in an empty case): paste a report, post or email in any language, Bangla included. Fixed rules find web addresses, domains (internationalized ones too), IP addresses, netblocks, AS numbers and email addresses at once, with no AI, reading defanged forms (`example[.]org`, `hxxps://`) and Bengali digits. Optionally the member's AI provider also finds names of organizations (and people and places where the case allows person entities); a name that is not in the text is dropped. Nothing is added until the member ticks it: ticked findings are added as hand-added entities with a note quoting the sentence they came from. Person-related values are offered only where the case allows them. `/api/v1/cases/{id}/extractions`; audit event `ai_extraction.create` (with AI only); database migration `0021_ai_extractions`.

### Security

- Dependencies patched for the open Dependabot alerts: `cross-spawn` 7.1.2 (command injection on Windows; build tools only), `minimatch` 11.0.12 (build tools only) and `filelock` 4.5.3 (used at runtime through `tldextract`).

### Upgrading from 0.5.0

- Four database migrations run with the `migrate` job as usual: `0018_ai_providers`, `0019_ai_summaries`, `0020_ai_agent` and `0021_ai_extractions`. Back up first, as always ([Upgrades](docs/DEPLOYMENT.md#upgrades)).
- One new setting, `NIGHTLOOM_AI_SECRET`, which encrypts users' AI keys. New installs get it from `make secrets`; for an existing `.env`, add it once: `echo "NIGHTLOOM_AI_SECRET=$(openssl rand -hex 32)" >> .env`. Without it everything else works and the AI providers page says AI is not set up. Keep it with the rest of `.env`: losing or changing it makes stored keys unreadable. Optionally, `NIGHTLOOM_AI_LOCAL_URLS` lists model servers on your network (such as Ollama) that users may pick ([AI providers](docs/DEPLOYMENT.md#ai-providers)).
- The worker talks to the AI providers users choose, over HTTPS, like a Shuttle; a local model server must be reachable from the worker.

### Known limitations

- AI features send at most about 60,000 characters of a case (summaries), 48,000 (the agent) or 20,000 of pasted text (names); larger cases are cut, most observed entities first, and the summary says so. Answers depend on the model; a local model may be slow or follow the instructions loosely, and an answer that is not the JSON asked for fails or comes without proposals.
- The agent proposes only passive lookups that are not person-related (and website visits where the case allows them), never active scans.
- Finding entities in text reads pasted text only (no files or web pages). The rules find network indicators and email addresses; names (organizations, people, places) need AI.
- Usage is counted in tokens; Nightloom does not know providers' prices or enforce a budget.
- Single-node deployment only (one host running the whole Compose stack).

- Backups stop Neo4j briefly, because Neo4j Community Edition can only be dumped while stopped.

## [0.5.0] - 2026-12-07

Time, and a new look. A case now remembers what changed and when: a timeline under the graph, a change log with a *Changes* tab, profile runs repeated daily or weekly, Certificate Transparency watches for lookalike domains and a map of where things are registered, all linked to the same time selection. The interface is redesigned in *warm clay* and made simpler: a shorter toolbar, a bar that says what is happening, and first steps for an empty case.

### Added

#### Time

- Timeline: *Timeline* on the graph toolbar opens a strip under the graph with one bar per day, week, month or year (whichever fits the case in at most 60 bars) counting the entities first seen then. Clicking a bar, dragging across several, or the arrow keys and Enter (Shift to extend) set *seen between* to those days, so the graph shows only what was seen then; *Show all times* clears it. The selected entity's first-to-last sighting is drawn under the bars. The strip's open or closed state is remembered in the browser.
- Change log: every entity and relationship a job or an editor adds, and every property value that changes, is recorded with when it was observed and by which Shuttle (and job) or person. `GET /api/v1/cases/{id}/changes` lists them newest first for a time window, by kind or for one entity, with counts. Deleting an entity deletes its history. When a Shuttle last checked something (`*_checked_at`) is not recorded as a change. Database migration `0015_change_log` adds the table; the history starts with the upgrade.
- Changes tab: the change log in words ("registrar changed example.org from … to …"), grouped by day, for all time, the last 24 hours, 7 or 30 days, or between two dates, with the kinds to show and counts; any member can read it. Click an entity to see only its changes (also linked from the entity's details), and *Show in graph* to select it on the Graph tab (`?entity=<key>`).
- Map: *Map* on the graph toolbar opens a world map under the graph showing where the shown entities are registered (the `country` of netblocks and ASNs from RDAP, of organizations from GLEIF or Wikidata), shaded by count, with Location entities as points. It follows the filters and the timeline; choosing a country, on the map or in the list beside it, selects its entities in the graph, and the selection is outlined on the map. It fits the places, with *Whole world* to zoom out. The country outlines (Natural Earth, public domain) ship with Nightloom and load only when the map is opened, so no map server learns what a case looks at. Its open or closed state is remembered in the browser.

#### Monitoring

- Scheduled monitoring: case owners can set a scan profile to run again daily or weekly on up to 25 of the case's entities (`/api/v1/cases/{id}/scan-schedules`; at most 10 per case; pause, resume, remove). The worker starts each run as requested by that owner, without the result cache, and only while the case is open and they still own it; otherwise the schedule shows why it did not run. Each schedule shows what its last run added or changed. Audited as `scan_schedule.create`, `.update` and `.delete`; the runs as `scan_run.create` by `system:scan-schedule`. Database migration `0016_scan_schedules`. In the web app, owners choose *Repeat: Every day / Every week* in *Run a profile*, and *Settings → Scheduled runs* lists the schedules with what their last run changed (linked to the Changes tab), why one did not run, and *Pause*, *Resume* and *Remove*.
- Certificate Transparency keyword watches: in *Settings → Certificate monitoring*, *Watch for: Lookalike domains in certificates (every day)* watches certificates for other domains containing the watched domain's name (`example` in `example-login.com`, `myexample.shop`). The new passive **`crtsh-keyword`** Shuttle searches crt.sh for unexpired certificates issued in the last 90 days and adds each lookalike as a Domain linked by `LOOKALIKE_OF`; it can also be run by hand. The check runs once a day; crt.sh is slow for such searches, so a timed-out check is retried the next day without losing anything. Names shorter than 4 letters (and internationalized ones) cannot be watched this way. New lookalikes show as alerts on the Graph tab ("3 new lookalike domains"). `POST /api/v1/cases/{id}/ct-watches` takes `kind` (`domain` or `keyword`); watches and alerts return it. Database migration `0017_ct_keyword_watches`.

#### Getting started

- First steps: an empty case shows three steps and asks *What do you want to look into?*. Nightloom recognises a domain, an IP address, an email address or a company name as you type (you can change it); *Add and look it up* adds it and runs *Quick domain recon* or *IP / network context*, *Just add it* only adds it, and *More types…* opens the full form.
- *What next?* at the top of a selected entity's side panel: *Look it up* runs the matching built-in profile on it in one click; the profiles and single sources stay below.

### Changed

- New look, *warm clay*: soft cream (light) or deep umber (dark) clay surfaces with the brass accent. Buttons, cards, menus, dialogs and the open tab are raised; fields, toggles, the tab tray and the graph's stage are pressed in. Cases in the list and the sections of a case's tabs are cards. Rounder corners. The app icon, favicon and browser theme colors follow the new background. Text and controls still meet WCAG AA contrast in both themes.
- A simpler graph toolbar: search, *Filters*, *Timeline*, *Map*, 2D/3D, *Views*, *More* and *Add entity*. *More* opens a second row with the tools used less often (*View*, *Jobs*, *Export*, *Add relationship*); whether it is open is remembered in the browser.
- A bar above the case graph says what is happening in plain words (*Looking up example.org with dns.*, a profile run's progress with a progress bar), with *Details* and *Cancel*, and once everything has finished, what it found (*Done: 2 lookups added 5 entities and 7 relationships.*) with *See what changed* and *Dismiss*. It replaces the running-job chip over the graph. Messages after starting a Shuttle or a profile now point to it.

### Fixed

- A case graph with a single entity (or with all its entities on one spot) no longer opens on an empty 2D canvas: the entity is framed in the middle of the free area. A graph too large or too small for the camera's zoom limits is now centered there too, rather than pushed aside.

### Upgrading from 0.4.0

- Three database migrations run with the `migrate` job as usual: `0015_change_log` (the change log; its history starts with the upgrade, so earlier changes are not listed), `0016_scan_schedules` (scheduled runs) and `0017_ct_keyword_watches` (keyword watches; existing watches stay domain watches). Back up first, as always ([Upgrades](docs/DEPLOYMENT.md#upgrades)).
- No new settings. The new Shuttle `crtsh-keyword` is in the backend image and needs nothing to configure.
- Browsers keep their own graph preferences: the timeline, the map and the toolbar's *More* row start closed.

### Known limitations

- The map shows where things are *registered* (a netblock's or ASN's RIR country, an organization's legal address), not where they are; Nightloom does not geolocate. Countries too small for Natural Earth's 1:50m outlines are listed beside the map but not drawn.
- Keyword watches search crt.sh once a day for certificates of the last 90 days and are best effort: crt.sh often times out on such searches, and a missed day is simply tried again. Names under 4 letters and internationalized names cannot be watched this way.
- Scheduled runs repeat at most daily, on up to 25 entities and 10 schedules per case, and only while the case is open and its owner may still run Shuttles.
- Single-node deployment only (one host running the whole Compose stack).

## [0.4.0] - 2026-11-26

Organizations, people, leaks and code. Ten new Shuttles look up a company's legal records at GLEIF and its facts on Wikidata, list the breaches of a site or an email address from Have I Been Pwned, find an organization's public GitHub repositories, their commit authors and the secrets their history exposes, and read the public profiles behind a username or an email address. Everything about people is opt-in per case and never followed by auto-pivot; breach and code Shuttles keep metadata and locations, never passwords or secret values.

### Added

#### Organizations

- Legal entity records: the **Legal entity record (GLEIF)** Shuttle (`gleif`, in the new `shuttles/gleif` package, passive) looks up an organization's Legal Entity Identifier at GLEIF (free, no API key, CC0 data) by its exact legal name, an LEI given as its name, or its `lei` property. It adds the LEI, legal name, jurisdiction, legal form, business register number, entity and LEI status and country to the organization, and the parent companies and direct subsidiaries (at most 50) reported to GLEIF. A name that matches several companies adds nothing; the job note lists their LEIs. It never keeps a sole proprietor's (a person's) record or any street address, and never runs in an auto-pivot.
- Relationship type `SUBSIDIARY_OF` (Organization → Organization: the source is owned by the target; the note says direct or ultimate parent).
- Organization properties `lei`, `legal_name`, `jurisdiction`, `legal_form`, `registered_as`, `entity_status`, `lei_status` and `gleif_checked_at`.
- Organization facts: the **Organization facts (Wikidata)** Shuttle (`wikidata`, in the new `shuttles/wikidata` package, passive) reads Wikidata (free, no key, CC0). For an organization, found by its exact English name or alias, an item ID as its name, or its `wikidata_id` or `lei` property: its official websites as Domains it `OWNS`, its country, LEI and industry, and its parent organizations and subsidiaries with `SUBSIDIARY_OF`. For a domain: the organizations whose official website it is. An ambiguous name adds nothing (the note lists the item IDs), items that are people are never kept, and it never runs in an auto-pivot.
- Organization properties `wikidata_id` and `wikidata_checked_at`.
- The side panel's *Public records* links an organization to its LEI record on GLEIF's search site and to its Wikidata item.

#### Breaches

- Breaches: the new `shuttles/hibp` package, breach metadata from Have I Been Pwned (CC BY 4.0), never passwords or leaked records. **Breaches of a site** (`hibp-breaches`, Domain, no key) lists a site's breaches from HIBP's public list; **Breaches of an email address** (`hibp-account`, Email, person-related) lists the breaches an address is in, with the operator's paid HIBP key in `NIGHTLOOM_HIBP_API_KEY`, and leaves out sensitive breaches. Neither runs in an auto-pivot.
- Relationship types `BREACH_OF` (Breach → Domain) and `EXPOSED_IN` (Email → Breach); Breach properties `title`, `added_at`, `verified`, `fabricated`, `spam_list` and `malware`.

#### Code intelligence

- Code intelligence: the **Repositories of an organization (GitHub)** Shuttle (`github-repos`, in the new `shuttles/github` package, passive) finds an organization's GitHub account (its `github_login` property, or a search for its name) and adds its public repositories (at most 100) with `HAS_REPOSITORY`, and its profile's website with `OWNS`. An ambiguous name adds nothing; private repositories, the account's email address and location are never kept. It works without a token (60 requests an hour); the operator can set `NIGHTLOOM_GITHUB_TOKEN` for more.
- Entity type `repository` (a public repository on GitHub, GitLab, Codeberg or Bitbucket, named `github.com/<owner>/<name>`), relationship type `HAS_REPOSITORY` (Organization → Repository), and organization properties `github_login` and `github_checked_at`.
- Commit authors: the **Commit authors of a repository (GitHub)** Shuttle (`github-commits`, person-related, passive) reads the latest 100 commits of a public GitHub repository and adds their GitHub accounts (Usernames) and commit email addresses (Emails), `CONTRIBUTED_TO` the repository, and `USES_EMAIL` where GitHub linked an address to an account. Bots and no-reply addresses are left out; author names, messages and code are never read. It runs only in cases that allow person-related entities, never in an auto-pivot.
- Relationship types `CONTRIBUTED_TO` (Username or Email → Repository) and `USES_EMAIL` (Username → Email).
- Exposed secrets: the **Exposed secrets in a repository (GitHub)** Shuttle (`github-secrets`, passive) scans the lines a public GitHub repository's latest commits added (10, or 30 with `NIGHTLOOM_GITHUB_TOKEN`) for likely secrets in precise formats (AWS, GitHub, GitLab, Slack, Stripe, Google, SendGrid, npm, OpenAI and Anthropic keys and tokens, unencrypted private keys). Each becomes an exposed secret located by repository, commit, file and line, with links to the commit and the line. The secret itself is never kept, in any form, and never tested.
- Entity type `secret_exposure` (*Exposed secret*: `<repository>@<commit>/<path>#L<line>`, with `kind`, `commit_url`, `file_url`, `committed_at`) and relationship type `HAS_EXPOSURE` (Repository → SecretExposure).

#### People

Person-related Shuttles run only in cases whose owner allowed person-related entities (with a recorded reason), never in an auto-pivot, and keep no photos or locations.

- Public profiles, both person-related (they run only in cases that allow it, never in an auto-pivot): **Public profile of a username (GitHub)** (`github-user`) reads a username's GitHub profile (display name, company, website, creation date, counts) as a SocialProfile; **Public profile of an email address (Gravatar)** (`gravatar`, new `shuttles/gravatar` package) looks an address up by its SHA-256 hash and adds its profile and the accounts its owner verified there. Neither keeps photos, locations, bios or descriptions.
- Relationship types `HAS_PROFILE` (Username or Email → SocialProfile) and `LINKED_ACCOUNT` (SocialProfile → SocialProfile); SocialProfile properties `display_name`, `company`, `job_title`, `website`, `created_at`, `followers` and `public_repos`.
- Username presence: the **Username on other platforms** Shuttle (`username-presence`, new `shuttles/usernames` package, person-related, passive) asks twelve platforms with clear existence checks (GitHub, GitLab, Codeberg, Hacker News, Docker Hub, npm, PyPI, DEV, Lobsters, Keybase, Chess.com, Lichess) whether an account with the name exists, and adds each one found as a SocialProfile rated C4, with a note that the same name is not proof of the same person. Only existence is read. It runs only in cases that allow person-related entities, never in an auto-pivot.

### Changed

- The worker reads two new optional settings, `NIGHTLOOM_HIBP_API_KEY` and `NIGHTLOOM_GITHUB_TOKEN`, passed to it by `deploy/compose.yaml`. A malformed value stops the worker at start with a message naming the variable; neither is ever stored with a case, logged or shown.
- Two new entity types, `repository` and `secret_exposure`, and nine new relationship types (`SUBSIDIARY_OF`, `BREACH_OF`, `EXPOSED_IN`, `HAS_REPOSITORY`, `CONTRIBUTED_TO`, `USES_EMAIL`, `HAS_EXPOSURE`, `HAS_PROFILE`, `LINKED_ACCOUNT`) appear in `GET /schema` and in the graph's menus for adding entities and relationships.

### Fixed

- The graph's first view is framed again once the saved pins have loaded and the first layout has settled, if the camera was not moved meanwhile: before, it kept the framing of the nodes' earlier places, so part of the graph could sit under the toolbar or the legend.
- Picking an entity in the graph's search puts it in the middle of the space the legend and controls leave free, no longer just above the legend.

### Upgrading from 0.3.0

- No migrations: the new types and properties need nothing in PostgreSQL or Neo4j. Back up first, as always ([Upgrades](docs/DEPLOYMENT.md#upgrades)).
- Optional: set `NIGHTLOOM_HIBP_API_KEY` in `.env` for *Breaches of an email address* ([Breaches of an email address](docs/DEPLOYMENT.md#breaches-of-an-email-address-optional)), and `NIGHTLOOM_GITHUB_TOKEN` for more than 60 GitHub requests an hour ([GitHub token](docs/DEPLOYMENT.md#github-token-optional)). Without them those Shuttles fail with a note (HIBP) or work more slowly (GitHub); nothing else changes.
- The person-related Shuttles stay unavailable in existing cases until an owner turns on **Allow person entities** in the case's *Settings* (the reason is recorded in the case activity).

### Known limitations

- Code intelligence covers GitHub only; Repository entities from GitLab, Codeberg or Bitbucket can be added by hand but no Shuttle reads them yet. Commit authors read the latest 100 commits, exposed secrets the latest 10 (30 with a token): older history is not searched.
- Secret detection matches precise key formats only, so generic passwords, high-entropy strings and keys of other services are missed, and a secret already removed in a later commit is still reported (the commit link shows where it was added).
- Username presence asks a fixed list of twelve platforms and only says that an account with the name exists, never that it belongs to the same person.
- GLEIF and Wikidata add data only for an exact name match; a company known by another name needs its LEI or Wikidata item ID.
- Single-node deployment only (one host running the whole Compose stack).

## [0.3.0] - 2026-11-23

Web reconnaissance and monitoring. Shuttles may now visit a site the way a browser does where the case allows it, and four new ones read its public files, recognize its software, hash its favicon and take its screenshot, kept with the case as evidence. Lookalike domains are found by generating typosquats, and case owners can watch domains in Certificate Transparency logs and get alerts when new certificates appear.

### Added

#### Website visits and web Shuttles

- Website visits: a new Shuttle mode, `visit`, for Shuttles that read a site's own public pages like a browser. They run where a case owner turns on **Allow website visits** in the case's *Settings* (`allow_site_visits`, off by default; migration `0013_site_visits`), or on verified domains; elsewhere they get `403` with `site_visits_disabled`. They may be in scan profiles (planned only where the case allows visits) but never in auto-pivots.
- Two Shuttles that visit the site (`shuttles/web`): **Site files** (`site-files`) reads robots.txt, security.txt and the sitemap, adds the paths and pages they list as URLs and records whether a security.txt exists, its expiry and its kinds of contact; **Web technologies** (`web-tech`) recognizes the software behind the home page (server, CMS, frameworks, analytics) and records its title and embedded analytics IDs. New Domain properties for both.
- Favicon hash: a new entity type, **Favicon**, named by the icon's MurmurHash3 in Shodan's form (`http.favicon.hash`; an unsigned spelling is accepted too), with `sha256`, `md5`, `mime_type` and `size_bytes`, and a new relationship, `HAS_FAVICON` (Domain or URL → Favicon). The **Favicon hash** Shuttle (`favicon`, visits the site, at most three requests) finds and hashes a domain's icon, so sites that serve the same icon meet on one node. A Favicon's side panel links to the same search on Shodan, FOFA and Censys.
- Screenshots: the **Screenshot** Shuttle (`screenshot`, Domain or URL, visits the site, never cached) draws the page in a new optional **browser service** (`make up SCREENSHOTS=1`, Compose profile `screenshots`: Playwright's browser server on an internal-only network; every request the page makes is answered by the worker through the guarded HTTP client) and keeps the picture with the case, with a perceptual hash (`screenshot_phash`) and the page's title on its URL. The side panel shows the screenshot and the case's pages that look alike (`GET /cases/{id}/screenshots/similar`). `make check-browser` checks the service's isolation; CI runs it.
- Evidence: Shuttles keep files with the case (`ctx.save_evidence`, PNG or JPEG, at most 5 MB) in the object storage, named by their SHA-256; members read them at `GET /cases/{id}/evidence/{name}`, and deleting a case deletes them (`case.graph_delete` reports `deleted_evidence`).

#### Lookalikes and monitoring

- Typosquat detection: the **Lookalike domains (typosquats)** Shuttle (`typosquats`, in `shuttles/dns`, passive) makes up to 500 lookalikes of a domain (typos, neighbouring keys, lookalike ASCII and Cyrillic characters, other suffixes) and asks public resolvers which are registered. Registered ones become Domains linked by the new `LOOKALIKE_OF` relationship, with the kind of change in the note; the domain gets `typosquats_checked_at`, `typosquat_candidates` and `typosquats_registered`.
- Certificate Transparency monitoring: case owners watch Domains of the graph (*Settings → Certificate monitoring*, at most 20 per case). The worker's sweep runs a crt.sh job for each every hour, in the owner's name and without the result cache; the first check is the baseline, and later new certificates and names become alerts on the Graph tab (*Show in graph*, *Mark seen* for editors and owners). New tables `ct_watches` and `ct_alerts` (migration `0014_ct_monitoring`), endpoints `/cases/{id}/ct-watches` and `/cases/{id}/ct-alerts`, audit actions `ct_watch.create`, `ct_watch.delete`, `ct_alert.create` and `ct_alert.acknowledge`.

#### Shuttle SDK

- Shuttles can declare `pivots: false` to stay out of auto-pivots (skipped as `not_in_pivots`); `GET /shuttles` returns it and the *Run Shuttle* panel says so. `typosquats` is the first.

### Changed

- Jobs record the keys of the entities they created in `stats.entities_new` (what certificate alerts point to).
- The worker now depends on the object storage (it saves evidence there), and the API and worker image includes `libatomic1` for Playwright's driver.
- Deleting a case also deletes its evidence; the `case.graph_delete` audit entry reports `deleted_evidence` when there was any.

### Upgrading from 0.2.0

- The `migrate` service applies migrations `0013` and `0014` on `make up`; nothing else is needed. Back up first, as always ([Upgrades](docs/DEPLOYMENT.md#upgrades)).
- Website visits are off in every existing case until an owner turns on **Allow website visits** in its *Settings*; verified domains may be visited without it.
- Screenshots need the optional browser service: start the stack with `make up SCREENSHOTS=1` (about 1 GB more of images). Without it, Screenshot jobs fail as *source unavailable* with a note saying why, and nothing else changes. `NIGHTLOOM_BROWSER_URL` points the worker at it (the default fits the Compose stack).

### Known limitations

- Certificate monitoring watches the exact domains chosen (and their subdomains in crt.sh's answer), not keywords or brands, and checks at most hourly; crt.sh being slow or down delays the alerts.
- Screenshots are of the page as first drawn (no scrolling, sign-in or clicks), and "pages that look alike" compares the pictures of one case only.
- Lookalike domains are found by DNS alone (a registered domain is one with name servers): a lookalike registered but kept on hold without name servers is missed.
- Single-node deployment only (one host running the whole Compose stack).

## [0.2.0] - 2026-11-21

Scanning at scale, and the first active checks. Scan profiles run several Shuttles on many entities at once, auto-pivot follows what they find, a result cache spares the sources, and case owners can verify domains they control so that the first two active Shuttles may check them. The case graph gains pins, saved views and a 3D view, and the whole interface has a new look, *Loom & thread*.

### Added

#### Scanning: profiles, auto-pivot and the result cache

- Scan profiles: run several Shuttles on one entity or a selection of up to 25 at once. Four built-in profiles (*Quick domain recon*, *Deep domain recon*, *IP / network context*, *Exposure check*) and profiles admins add on the new *Profiles* page (`/scan-profiles`, migration `0010_scan_profiles`). A run plans every (Shuttle, entity) pair the guardrails allow (at most 100 jobs, two runs in progress per user) and queues its jobs only as the requester's job slots free up, so the per-user limit holds (`/cases/{id}/scan-runs`; the worker queues the next jobs after each one, and every minute). The Jobs panel shows each run with its progress, *Cancel run* and its jobs; jobs report `run_id`. Audited as `scan_profile.*`, `scan_run.create` and `scan_run.cancel`.
- Auto-pivot: *Pivot from here* runs a profile on infrastructure entities, then again on the infrastructure it finds (never people or organizations, never person-related Shuttles), up to 2 hops, 200 jobs and 500 new entities per pivot. Only in cases whose owner turned on *Allow auto-pivot* in *Settings* (`allow_auto_pivot`, off by default); `pivot: true` on `POST /cases/{id}/scan-runs`, refused with `403` elsewhere. The Jobs panel shows a pivot's new entities, hop and the limit it reached (migration `0011_auto_pivot`).
- A result cache for passive Shuttles: running a Shuttle again on the same entity reuses its recent results instead of asking the source again. Shuttles declare how long (`cache_ttl_seconds`: DNS and reverse DNS 1 hour; crt.sh, RIPEstat and InternetDB 24 hours; RDAP and Wayback 7 days; never for active Shuttles), and the key includes the Shuttle's version. Cached findings are replayed through the same checks as a live run, so the case's person gate applies again, and provenance keeps when the source was asked. Per case by default (`NIGHTLOOM_RESULT_CACHE_SCOPE=case`; `instance` or `off`), with a size cap and a purge every 10 minutes (migration `0009_result_cache`).
- *Use recent results* before a run, and *From cache · fetched …* with *Run fresh* in the Jobs panel (`fresh` on `POST /cases/{id}/jobs`; jobs report `use_cache`, `from_cache` and `cached_fetched_at`, Shuttles `cache_ttl_seconds`).
- An admin *Cache* page (`GET`/`DELETE /admin/result-cache`) and *Settings → Cached Shuttle results* for case owners (`DELETE /cases/{id}/result-cache`), audited as `result_cache.clear` with counts only.

#### Active Shuttles and ownership verification

- Ownership verification: case owners add a domain in *Settings → Verified domains* and prove they control it with a DNS TXT record (`_nightloom-challenge.<domain>`) or a file at `https://<domain>/.well-known/nightloom-verification.txt`. The worker checks the proof (*Check now*), re-checks verified domains every day, revokes a verification whose proof disappeared and expires it after 30 days unless renewed (`/cases/{id}/verifications`, migration `0012_ownership_verification`, audited as `ownership.*`). Active Shuttles now run on what a verification covers (the domain, its subdomains and the public addresses it resolves to, confirmed again before an address is scanned) instead of being refused outright; elsewhere they get `403` with `target_not_verified`.
- The first active Shuttles (`shuttles/active`), which run only on verified targets and are never cached: **Web server headers and TLS** (`http-headers`, on a domain) records the HTTPS status, the security headers sent and missing, `Server` / `X-Powered-By`, HSTS, the TLS version, whether the certificate was valid, the address and service that answered, the certificate presented and the named software as Technologies (same-host redirects only, headers only); **Common open ports** (`port-check`, on an IP address) tries a plain TCP connect to 20 common ports, four at a time, closes each at once without sending anything, and adds the open ones as Services. New Domain and IP address properties for both.

#### Graph and views

- 2D graph interactions: drag an entity to pin it where you drop it (or a whole selection), saved per user and case (`GET`/`PUT /cases/{id}/layout`, migration `0007_graph_layouts`); unpin from the side panel, a node menu or *View → Unpin all*.
- Zoom toward the pointer, trackpad two-finger panning (with a *Scroll wheel* setting), rotation (Alt or right-drag, ⟲ / ⟳, twist), Ctrl/⌘+click and Shift+drag selection, a minimap, and full keyboard control with announcements and a shortcuts dialog.
- Shorter labels on the canvas: certificates show their subject's common name or a short fingerprint, long values are cut in the middle.
- Saved views: named snapshots of a case graph's camera, filters, expanded groups and pins, shared with the case's members (`/cases/{id}/views`, migration `0008_saved_views`, audited as `view.create` / `view.update` / `view.delete` without names). A *Views* menu (or <kbd>V</kbd>) applies one with *Undo*; editors and owners save views, and a view's creator or an owner updates, renames or deletes it; *Copy link* shares `?view=<id>`.
- Saved views store version 2 of the view state: `mode` (`2d` or `3d`), an optional `camera3d` and the `depth`. Version-1 views still load, in 2D.
- A 3D view of the case graph (*2D | 3D* on the toolbar, kept in the URL as `?mode=3d` and remembered per browser): the same layout, pins, selection, filters and groups, with depth by first seen (oldest at the back, undated entities on their own plane, a date ruler), by entity type, or flat. Orbit, pan, zoom toward the pointer, fly-to, box selection, drag to pin (the same pins as 2D), the node menu, a minimap and the full keyboard map with the same announcements. Loaded only when used (three.js and React Three Fiber in their own chunk, about 200 KiB gzip); without WebGL the graph stays in 2D with a notice.

#### Interface

- The sign-in page shows a slow 3D loom beside the form (behind it on narrow screens): a brass weft passing over and under the warp threads, knots forming where it crosses. It is fetched only after the form is ready and the browser is idle, from the 3D view's three.js chunk, at most 30 frames a second, paused while hidden or off-screen; a still drawing of the same loom is shown with reduced motion, Save-Data, without WebGL, or if it fails to load. `make web-size` also checks that the sign-in page's initial JavaScript has no three.js.
- Every page has its own title ("Cases · Nightloom", "*case* · Graph · Nightloom", …), the 404 page has the new look and shows the address, and Nightloom has a knot-on-thread app icon (SVG and PNG sizes) and a web manifest.
- Loading states show what is loading over still skeleton lines; a page whose list fails to load offers *Try again*.

#### Development

- `make web-size` (run in CI) checks the built bundle against `apps/web/bundle-budget.json`.
- `make screenshots` takes the README screenshots (`docs/images/`) on a throwaway stack of its own with fictional demo data; it also shows a profile run in the Jobs panel, the case settings' *Verified domains* and the admin *Scan profiles* page.
- Browser tests of the sign-in loom and axe-core accessibility checks (`@axe-core/playwright`) of every screen in both themes.

### Changed

- The graph's initial view and *Reset view* fill 85% of the canvas left free by the legend, the zoom controls and the minimap (2D and 3D), instead of leaving wide margins; a tiny graph is not blown up.
- 2D labels never overlap: the canvas places them itself, keeping only those with room, except the hovered, selected and keyboard-focused entities' labels, which always show.
- One focus ring everywhere: text fields now get the same 2px brass outline as buttons and links. The edges of text fields, selects and switches use a new `--control-line` token with at least 3:1 contrast in both themes.
- The contrast test reads the stylesheets, so every text color in use, and every text and background pair declared together, is checked in both themes.
- `prefers-reduced-motion` now ends every CSS animation and transition at once.
- The case graph's outer region is named "Case graph" (it had the same name as the graph stage inside it).

### Upgrading from 0.1.0

- The `migrate` service applies migrations `0007` to `0012` on `make up`; nothing else is needed. Back up first, as always ([Upgrades](docs/DEPLOYMENT.md#upgrades)).
- New optional settings, all with defaults: `NIGHTLOOM_RESULT_CACHE_SCOPE`, `NIGHTLOOM_RESULT_CACHE_MAX_BYTES` and `NIGHTLOOM_RESULT_CACHE_MAX_ENTRY_BYTES` (see `.env.example`).
- Active Shuttles connect from the worker to the verified targets themselves (HTTPS, HTTP and 20 common TCP ports); a firewall in front of the worker host decides whether they can.

### Known limitations

- Only two active Shuttles, and they run one at a time (not in scan profiles or auto-pivots).
- Ownership can only be proven for domains (an address is covered through a verified domain that resolves to it).
- Single-node deployment only (one host running the whole Compose stack).
- Backups stop Neo4j briefly, because Neo4j Community Edition can only be dumped while stopped.

## [0.1.0] - 2026-11-19

First release: self-hosted, passive collection of public infrastructure data into per-case investigation graphs.

### Added

#### Investigations and ethics guardrails

- Investigation cases with a mandatory purpose (30–2,000 characters), a legal basis (owned assets, authorized engagement, threat intelligence, journalism, academic research, self-assessment or other) and an acknowledgement of the [ethics policy](https://github.com/TheRealNightmare/nightloom/blob/main/ETHICS.md) version in force.
- Case membership with owner, editor and viewer roles; only members can see a case, admins included.
- Case lifecycle: open, closed, archived and deleted; changing the purpose or legal basis requires a reason.
- Person-related entity types are off by default and can only be enabled per case with a written reason.
- Per-case activity feed built from the audit log.

#### Graph and entity model

- Shared entity model (`nightloom-core`) with 19 entity types, each with a sensitivity (infrastructure, organization or person) and validated properties.
- Canonical keys, so the same entity found in different spellings becomes one node; identical keys on every supported Python version.
- Relationship allow-list per pair of entity types, and provenance on every entity and relationship (source, first and last seen, confidence, Admiralty reliability and credibility).
- Per-case graphs stored in Neo4j; manual entities and relationships from the web UI.
- `GET /schema` exposes types, sensitivities and the relationship allow-list to the UI.
- Export as JSON (with provenance), GraphML or CSV (ZIP); person-related values are redacted by default, and including them requires a case owner and a recorded reason. Exports are limited in size and rate.

#### Shuttles

- Shuttle SDK (`nightloom-sdk`): the Shuttle contract and metadata, an entry-point registry, test helpers and a guarded HTTP client (SSRF checks after DNS resolution, per-host rate limits, response size and time limits).
- Background jobs on a Celery worker with Valkey: queued, running, succeeded, failed and cancelled states, shown live in the case graph's *Jobs* panel.
- `registrable-domain`: links a subdomain to its registrable domain using the bundled Public Suffix List; no network.
- `dns`: public DNS records (A, AAAA, CNAME, MX, NS, TXT, SOA, CAA, DMARC) through public resolvers only.
- `reverse-dns`: PTR names for an address or a netblock of up to 256 addresses, with forward confirmation.
- `crtsh`: subdomains and recent certificates from Certificate Transparency logs via crt.sh.
- `rdap`: registration data for domains, IP addresses, netblocks and ASNs; keeps organization names only, never contact details.
- `ripestat`: announced prefixes, origin ASes and AS holders from RIPEstat.
- `internetdb`: open ports, CPEs, CVE IDs, tags and hostnames from Shodan InternetDB (free for non-commercial use only).
- `wayback`: archived URLs and subdomains from the Wayback Machine; query strings reduced to parameter names, URLs containing email addresses or credentials dropped.

#### Security

- Server-side sessions in `HttpOnly`, `SameSite=Strict` cookies (`Secure` in production), with idle and absolute expiry and instant revocation.
- CSRF protection (double submit, bound to the session) on every state-changing request.
- Argon2id password hashing off the event loop, with a 12–128 character policy.
- Admin, analyst and viewer roles; the last active admin cannot be demoted or deactivated.
- Sign-in rate limits per email and per client IP, failing closed when Valkey is unavailable; uniform errors and timing for unknown accounts.
- Real client IPs only from trusted proxies (nginx, and Caddy or cloudflared in production).
- Security headers (CSP, `X-Frame-Options` and others) from nginx and the API; production refuses to start with placeholder secrets.

#### Audit log

- Append-only, hash-chained audit log in PostgreSQL for sign-ins, password changes, rate limiting, user management, authorization denials, case and graph changes, jobs and exports, with request IDs.
- Admin *Audit log* page with filters (action, outcome, actor, case, dates), event details and chain verification.

#### Deployment and operations

- Docker Compose stack: API, worker, web (nginx), PostgreSQL, Neo4j Community, Valkey and SeaweedFS (S3-compatible).
- Production overrides: only the edge publishes ports; HTTPS through Caddy (automatic certificates) or Cloudflare Tunnel; log rotation and memory limits; a small-host variant for 8 GB machines such as a Raspberry Pi 4B.
- `make secrets` generates a production `.env` with random secrets.
- `make backup` and `make restore`: PostgreSQL, Neo4j and the evidence bucket in one checksummed archive, with a manifest.
- Multi-architecture (`linux/amd64`, `linux/arm64`) images published to GHCR as `ghcr.io/therealnightmare/nightloom-backend` and `ghcr.io/therealnightmare/nightloom-web`, with SBOMs and build provenance attestations; production pulls them by `NIGHTLOOM_VERSION`.
- Release automation: version consistency checks, a tag-triggered release workflow and `make bump-version`.

#### Web UI

- React + TypeScript single-page app with sign-in, session handling and a forced password change for temporary passwords.
- Case list, case creation form and case workspace (graph, members, activity, settings).
- Interactive Sigma.js graph: add entities and relationships, side panel with provenance and connections, search, legend, run Shuttles on the selected entity.
- Graph filters (source, sensitivity, time seen, confidence, reliability and credibility, focus, isolated entities) kept in the URL; large groups of leaf neighbours collapsed into one node.
- Admin *Users* page: create users with a temporary password shown once, change roles, deactivate and reactivate, revoke sessions, reset passwords.
- Version shown in the account menu.

### Known limitations

- No auto-pivot yet: every Shuttle is run by hand on one entity.
- Passive Shuttles only; nothing contacts the investigated targets directly.
- Single-node deployment only (one host running the whole Compose stack).
- Backups stop Neo4j briefly, because Neo4j Community Edition can only be dumped while stopped.

[Unreleased]: https://github.com/TheRealNightmare/nightloom/compare/v0.8.0...HEAD
[0.8.0]: https://github.com/TheRealNightmare/nightloom/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/TheRealNightmare/nightloom/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/TheRealNightmare/nightloom/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/TheRealNightmare/nightloom/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/TheRealNightmare/nightloom/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/TheRealNightmare/nightloom/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/TheRealNightmare/nightloom/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/TheRealNightmare/nightloom/releases/tag/v0.1.0
