# Roadmap

Milestones are ordered but not dated. Checked items are done; everything else is planned.

**Now:** 0.8.0 is out and M8 is complete. The next milestone (M9) is being planned; ideas so far are Ariadne's Thread (how two entities connect), enforcing case retention periods, and `robots.txt` for Shuttles that visit sites.

## M0 — Foundation

Complete.

- [x] Repository foundation (docs, license, templates, repo hygiene)
- [x] API skeleton (FastAPI)
- [x] CI (lint, tests, DCO check)
- [x] Docker Compose infrastructure (PostgreSQL, Neo4j, Valkey, S3-compatible object storage)
- [x] Database wiring
- [x] Web skeleton (React + Vite + TypeScript)
- [x] Auth backend (sessions, CSRF, roles, user management, sign-in rate limits)
- [x] Web sign-in (login screen, session handling, password change)
- [x] User management UI
- [x] Audit log (append-only, hash-chained; sign-in and user-management events)
- [x] Cases backend (stated purpose, legal basis, membership, audit)
- [x] Cases UI
- [x] Entity schema with provenance
- [x] Case graph view (manual entities)
- [x] Shuttle SDK + Celery worker (first built-in Shuttle: `registrable-domain`, no network)
- [x] First networked Shuttle (DNS) and "Run Shuttle" in the web UI

## M1 — Infrastructure MVP

Passive infrastructure Shuttles from free public sources, then a graph UI good enough to work in.

- [x] 1.1 Certificate Transparency Shuttle (`crtsh`: subdomains and certificates via crt.sh)
- [x] 1.2 RDAP Shuttle (`rdap`: domain, IP, netblock and ASN registration data)
- [x] 1.3 ASN/BGP Shuttle via RIPEstat (`ripestat`: IP → prefix → ASN, AS holders, announced prefixes)
- [x] 1.4 Shodan InternetDB Shuttle (`internetdb`: open ports, CPEs, CVEs, tags, hostnames; no key; non-commercial use)
- [x] 1.5 Wayback Machine CDX Shuttle (`wayback`: historical URLs and subdomains; query strings stripped, only parameter names kept; no key)
- [x] 1.6 Reverse DNS Shuttle (`reverse-dns`: PTR names for an address or a netblock of up to 256 addresses, forward-confirmed; same resolver policy as `dns`)
- [x] 1.7 Graph UX and export (filters kept in the URL, collapsed groups of leaves, JSON/GraphML/CSV export with person data redacted by default)
- [x] Release v0.1 ([0.1.0](../CHANGELOG.md#010---2026-11-19))
  - [x] R1 Production deployment (`deploy/compose.prod.yaml` with HTTPS through Caddy or Cloudflare Tunnel, real client IPs through the edge, `make secrets`, `make backup` / `make restore`, small-host variant; see [DEPLOYMENT.md](DEPLOYMENT.md))
  - [x] R2 User management UI (Users page with temporary passwords shown once, forced password change at first sign-in, password reset, Audit log page with filters, details and chain verification)
  - [x] R3 Release automation (one version everywhere with `make bump-version` and a CI check, CHANGELOG, tag-triggered release workflow publishing multi-architecture images to GHCR with SBOM and provenance attestations, production pulling the images by `NIGHTLOOM_VERSION`; see [RELEASING.md](RELEASING.md))
- [x] Fix: jobs stuck in `running` (a crt.sh job outlived its timeout and its soft limit, was killed at the hard limit without a record, and the reaper only ran when the next job started). Every job now has a deadline enforced in four layers (timeout, soft limit, hard limit recorded by the worker's main process, a reaper every minute), the event loop always closes, and the *Jobs* panel marks overdue jobs. See [Deadlines](architecture/jobs.md#deadlines-every-job-ends).

## UI redesign (Loom & thread) — done

A new look for the web UI, in steps that each keep every screen working. All six steps are done.

- [x] U1 Design tokens, light and dark theme, self-hosted fonts, every existing screen restyled
- [x] U2 The 2D graph in the new look (knots and threads)
- [x] U3 2D graph interactions (drag and pin, saved per user and case; zoom, pan and rotation with mouse, trackpad, touch and keyboard; box selection and moving a selection; a minimap; shorter canvas labels)
- [x] U4 Saved views (named snapshots of the camera, filters, expanded groups and pins, shared with the case's members; apply with undo, links that open a view)
- [x] U5 3D graph view (React Three Fiber, lazily loaded: the same layout and pins in space, depth by first seen, type or flat, orbit / pan / zoom / fly-to with mouse, trackpad, touch and keyboard, HTML labels, a minimap, 2D fallback without WebGL; saved views remember 2D or 3D)
- [x] U6 The 3D loom on the sign-in page (lazily loaded after the form, still drawing with reduced motion, Save-Data or no WebGL), and polish: one focus ring, skeleton loading states, errors with *Try again*, page titles, a themed 404 page, app icons and a web manifest, reduced motion everywhere, contrast checked from the stylesheets, axe-core checks of every screen in both themes, README screenshots (`make screenshots`)

## M2 — Auto-pivot and active checks

Complete (0.2.0).

- [x] Auto-pivot (*Pivot from here*, where the case owner allows it: the same profile on the infrastructure it finds, up to 2 hops, 200 jobs and 500 new entities; passive only, never through people or organizations)
- [x] Scan profiles (four built in, admin-defined ones; runs on up to 25 entities, released within the per-user job limit, grouped in the Jobs panel, cancellable)
- [x] Result cache (per-Shuttle lifetimes, per case by default, replay through the case's checks, *Run fresh*, admin and owner clearing)
- [x] Ownership verification before active Shuttles may run against a target (per case, owners; DNS TXT record or a file on the website; covers subdomains and the domain's addresses; re-checked daily, revoked when the proof disappears, 30 days unless renewed)
- [x] First active Shuttles on verified targets: web server headers and TLS, and a gentle TCP check of 20 common ports
- [x] Release v0.2 ([0.2.0](../CHANGELOG.md#020---2026-11-21))

## M3 — Web recon and monitoring

Complete (0.3.0).

- [x] Web recon Shuttles: site files (robots.txt, security.txt, sitemap) and web technologies, behind a per-case *Allow website visits* switch
- [x] Favicon-hash pivot: the icon as a Favicon entity named by Shodan's hash, shared by the sites that serve it, with search links to Shodan, FOFA and Censys
- [x] Screenshot pivots: screenshots in a sandboxed browser with no network of its own, kept as evidence, with a perceptual-hash *Looks like* list
- [x] Typosquat detection: up to 500 lookalikes per domain, registered ones linked with `LOOKALIKE_OF`, never in auto-pivots
- [x] Certificate Transparency monitoring: watched domains checked hourly with crt.sh, new certificates and names as alerts on the Graph tab
- [x] Release v0.3 ([0.3.0](../CHANGELOG.md#030---2026-11-23))

## M4 — Organizations, people, leaks, code intel

Complete (0.4.0).

Person-related Shuttles are opt-in per case (`allow_person_entities`), declare `sensitivity: person` and never run in an auto-pivot. Breach and code Shuttles keep metadata and locations, never passwords, credentials or secret values, and never test them.

- [x] Organization Shuttles
  - [x] 4.1 Legal entity records and corporate parents from GLEIF (`gleif`; `SUBSIDIARY_OF`)
  - [x] 4.2 Organization facts from Wikidata (`wikidata`): official websites, country, LEI, industry, parents and subsidiaries; the organizations behind a domain
- [x] Breach/leak metadata Shuttles
  - [x] 4.3 Breaches of a site (Have I Been Pwned's public breach list, no key: name, date, data types, account count), and the breaches an email address appears in (the operator's own HIBP key; person-gated). Never passwords, paste contents or credentials
- [x] Code-intelligence Shuttles
  - [x] 4.4 Repositories: an organization's public GitHub repositories and their languages, topics and homepages (new Repository type; optional GitHub token for higher rate limits)
  - [x] 4.5 Commit authors: the usernames and email addresses in a public repository's recent history (person-gated)
  - [x] 4.6 Exposed secrets: likely secrets in a public repository's recent history, recorded by kind, file and commit link only: never the value, never tested
- [x] Person-related Shuttles with guardrails (gated, never in auto-pivot)
  - [x] 4.7 Public profiles: a GitHub user's public profile (name, company, blog, repositories) and an email address's public Gravatar profile and linked accounts; no photos, no location
  - [x] 4.8 Username presence: whether a username exists on a curated list of platforms with public profile pages, as low-rated leads (the same name is not proof of the same person)
- [x] Release v0.4 ([0.4.0](../CHANGELOG.md#040---2026-11-26))

## M5 — Time

Complete (0.5.0).

Decisions (2026-11-30):
- Time in the graph is what Nightloom already records: each entity's and relationship's first and last sighting. The timeline counts entities by first sighting and sets the existing *seen between* filter, so the graph, the Filters panel, links and saved views all share one time selection.
- Change diffs need history the graph does not keep (it holds only the latest properties): a per-case change log, written by the worker as findings are merged (entity or relationship added, property changed), read as "what changed between two dates".
- Scheduled monitoring re-runs a scan profile on a case's chosen entities daily or weekly, opt-in by the owner, under the owner's job limit and rights (re-checked at each run, like Certificate Transparency watches), and alerts on changes from the change log.

- [x] Timeline view (a strip under the graph: entities by first seen per day, week, month or year; choosing bars filters the graph to that time)
- [x] Change log (what each observation added or changed: entities, relationships, property values; `GET /cases/{id}/changes` by time window, kind or entity)
- [x] Change diffs (a *Changes* tab: what changed between two dates or for one entity, linked to the graph)
- [x] Scheduled monitoring (beyond the hourly Certificate Transparency watches of 0.3.0): daily or weekly profile runs by case owners, set from *Run a profile*, managed under *Settings*
- [x] Keyword watches for Certificate Transparency (certificates for any name containing a word)
- [x] Linked map and timeline views (a country map under the graph that follows the timeline and filters, and selects in the graph)
- [x] Release v0.5 ([0.5.0](../CHANGELOG.md#050---2026-12-07))

## Redesign (Warm clay) — done (0.5.0)

A simpler interface in *warm clay*, following Shneiderman's eight golden rules ([Interface rules](architecture/web-ui.md#web-ui)):

- [x] The clay theme: raised controls and cards, pressed-in fields and wells, in cream and deep umber
- [x] A shorter graph toolbar (*More* for the tools used less often) and a bar that says what is happening and, at the end, what it found
- [x] First steps for an empty case, and *What next?* for a selected entity

## M6 — AI analyst — done (0.6.0)

Complete (0.6.0).

- [x] AI analyst (bring your own key, local model servers such as Ollama)
  - [x] Providers and keys: each user's own, encrypted, tested by the worker (API)
  - [x] Settings page for providers, and *local AI models only* in case settings
  - [x] First AI feature: a case summary (no person-related data sent), with each user's usage
- [x] Agent mode: a private conversation about the case that proposes lookups; nothing runs until the analyst approves it
- [x] Multilingual entity extraction (including Bangla): find entities in pasted text by rules and, optionally, with AI; you tick what is added
- [x] Release v0.6 ([0.6.0](../CHANGELOG.md#060---2026-12-13))

## M7 — Evidence and interoperability — done (0.7.0)

Complete (0.7.0), except pushing to OpenCTI, which moved to M8.

- [x] Evidence capture with hashes (0.3.0 keeps screenshots as evidence named by their SHA-256)
  - [x] Uploaded files kept as evidence, checked by type and named by their SHA-256
  - [x] Hash-chained chain of custody for every file, screenshots included, with *Check the file* and *Check the chain*
  - [x] Evidence bundle (.zip) with the files, a manifest of hashes, the custody log and a checker
- [x] Patterns (playbooks): steps that run Shuttles on what earlier steps found; built-in, own and shared
- [x] Import/export: STIX 2.1, GraphML, MISP, PDF (GraphML export since 0.1)
  - [x] STIX 2.1 export: standard STIX objects where they exist, a Nightloom extension for the rest and for provenance, deterministic IDs
  - [x] STIX 2.1 import, reviewed before anything is added
  - [x] MISP event export: one event, every entity an attribute (never for IDS), relationships in its report
  - [x] PDF case report
- [x] Integrations
  - [x] Signed webhooks per case (JSON, Slack, Discord): certificate alerts, ended runs, scheduled runs that changed something
  - [x] Push a case to MISP over its API: admins connect servers, owners push the export's event, which later pushes update
- [x] Release v0.7 ([0.7.0](../CHANGELOG.md#070---2026-12-22))

## M8 — Community — done (0.8.0)

Complete (0.8.0).

- [x] Push a case to OpenCTI over its API (from M7): admins connect servers, owners push the STIX export to OpenCTI's file import
- [x] Collaboration
  - [x] Comments on entities: threads in the side panel, written by editors and owners; @mentions of members with an inbox and an unread count
  - [x] Live updates and presence: see who else is in a case, and graph and comment changes as they happen
- [x] Browser extension: send a page's domain and address, entities in selected text and screenshots to a case, with personal API tokens
- [x] Shuttle registry: a community index of third-party Shuttles with install steps; each stays off until an admin enables its installed version
- [x] Release v0.8 ([0.8.0](../CHANGELOG.md#080---2026-12-23))
