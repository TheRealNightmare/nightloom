# Nightloom

[![Latest release](https://img.shields.io/github/v/release/TheRealNightmare/nightloom?sort=semver)](https://github.com/TheRealNightmare/nightloom/releases/latest)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![CI](https://github.com/TheRealNightmare/nightloom/actions/workflows/ci.yml/badge.svg)](https://github.com/TheRealNightmare/nightloom/actions/workflows/ci.yml)

**Every thread, woven into the full picture.**

![A Nightloom case graph in the dark theme: knots for domains, IP addresses, netblocks, ASNs, URLs and an organization, joined by threads, with the graph toolbar above and the legend of entity types beside it.](docs/images/graph-2d-dark.png)

Nightloom is an open-source, self-hosted OSINT tool that collects **public** information and maps it as an interactive investigation graph. Start from a domain, IP address, organization or other entity, let Nightloom pivot through public data sources, and explore how everything connects — with provenance, evidence and an audit trail for every finding.

> **Status: 0.8.0.** Everything under [Features](#features) works today; Ariadne's Thread is the one planned feature still missing. See the [changelog](CHANGELOG.md) and the [roadmap](docs/ROADMAP.md).

## The interface

The web UI has sign-in, **investigation cases** (purpose, legal basis, members, activity) with an interactive graph that Shuttles fill with public data, user management and the audit log for admins, and a separate **demo graph** with fictional `example.org` data, clearly labelled "Demo data".

Its look is *warm clay*: calm, soft surfaces in cream or deep umber with a brass thread. Things you can press are raised like clay, and places that hold things (fields, the graph's stage) are pressed in; there are no gradients or glows. Entities are knots and relationships are threads; headings are set in Fraunces, the interface in Source Sans 3 and keys, IDs and timestamps in JetBrains Mono, all served by Nightloom itself. There is a light and a dark theme: the system setting is followed until you pick one with the toggle in the top bar.

The sign-in page shows a slow 3D loom beside the form: a brass weft passing over and under the warp threads, knots forming where it crosses. It loads only once the form is ready and the browser is idle, never takes focus, and gives way to a still drawing of the same loom with reduced motion, Save-Data, or without WebGL. Every page has its own title ("Cases · Nightloom"), and Nightloom can be installed as an app from the browser (it has a web manifest and icons).

### Screenshots

All data in these pictures is fictional (`example.org`, documentation IP ranges and AS numbers); `make screenshots` takes them again on a throwaway stack of its own.

| | |
| --- | --- |
| ![The sign-in page in the dark theme: the 3D loom on the left, its brass weft crossing the warp threads with a few colored knots, and the sign-in form on the right.](docs/images/signin-dark.png) | ![The cases list in the light theme: three cases with their status, legal basis, the user's role and when each was last updated.](docs/images/cases-light.png) |
| Sign-in (dark) | Cases (light) |
| ![The case graph in the light theme: the same knots and threads on cream clay.](docs/images/graph-2d-light.png) | ![The case graph in 3D with depth by time: the oldest entities at the back, the newest in front, above a date ruler.](docs/images/graph-3d-time-dark.png) |
| Graph, 2D (light) | Graph, 3D with depth by time (dark) |
| ![The Views menu open over the graph, listing three saved views with who saved them and when, and "Save current view…".](docs/images/saved-views-dark.png) | ![The Jobs panel above the graph: a finished run of the Parent domains profile on three entities, with its progress bar, above single jobs, each with its duration and counts.](docs/images/jobs-dark.png) |
| Saved views | Jobs, with a profile run |
| ![The Verified domains section of a case's settings in the light theme: example.org verified until December 16 with the DNS TXT record to publish shown below it, and example.net not found because the file was missing.](docs/images/verified-domains-light.png) | ![The admin Scan profiles page in the dark theme: the four built-in profiles and an admin's Parent domains profile, each with its Shuttles.](docs/images/profiles-dark.png) |
| Verified domains (light) | Scan profiles (dark) |
| ![A certificate alert above the graph in the dark theme: example.org has two new certificates and three new names, staging.example.org, vpn.example.org and the lookalike examp1e.org, with Show in graph and Mark seen.](docs/images/certificate-alerts-dark.png) | ![A login page selected in the light theme: the side panel shows its screenshot and, under Looks like, the copy of the page on the lookalike examp1e.org.](docs/images/screenshot-light.png) |
| Certificate monitoring alert (dark) | Screenshot and pages that look alike (light) |
| ![The organization Example Ltd selected in the light theme: the graph highlights its two GitHub repositories and the three domains it owns, and the side panel shows its LEI record details and Public records links to GLEIF and Wikidata.](docs/images/organization-light.png) | ![An exposed secret selected in the dark theme: the graph highlights it next to the repository github.com/example-ltd/shop-api, and the side panel shows its kind, Stripe live secret key, with links to the commit and the line, never the secret itself.](docs/images/exposed-secret-dark.png) |
| An organization's public records (light) | An exposed secret in a repository (dark) |
| ![The case graph in the light theme with the map open under it: the United Kingdom, the United States, Germany and the Netherlands shaded by how many entities are registered there, and the United Kingdom chosen in the list beside the map, which selects its netblock, ASN and company in the graph.](docs/images/map-light.png) | ![An empty case in the dark theme: three numbered steps (add what you know, look it up, follow the threads) above a box asking what you want to look into, with example.com typed in, recognised as a domain, and the buttons Add and look it up and Just add it.](docs/images/first-steps-dark.png) |
| Map under the graph (light) | First steps in an empty case (dark) |
| ![The AI panel above the graph in the dark theme, on its Agent view: the question "What looks suspicious in this case?" and the agent's answer, written with a local model, naming the lookalike examp1e.org and the address hosting it, with two proposed lookups below, one already started and one with Run and Dismiss.](docs/images/ai-agent-dark.png) | ![The Find entities in text dialog in the light theme: from a Bangla phishing warning with a defanged address and Bengali digits, it found a URL, an IP address, an AS number, a netblock and a domain, each with the sentence it came from and ticked to be added.](docs/images/extract-light.png) |
| The AI agent (dark) | Find entities in text (light) |
| ![The Evidence tab of a case in the light theme: two files kept with the case, a picture of the copied login page and the customer's email that reported it, each attached to examp1e.org with its description, size, SHA-256 and who added it, above the case's chain of custody.](docs/images/evidence-light.png) | ![The Patterns page in the dark theme: the three built-in patterns and an admin's shared Lookalike follow-up pattern, each with its numbered steps and the Shuttles they run.](docs/images/patterns-dark.png) |
| Evidence and chain of custody (light) | Patterns (dark) |
| ![The lookalike examp1e.org selected in the light theme: its Comments section in the side panel holds a thread where the admin asks Sam Okafor, by an @mention, to check who hosts the copied login page, and Sam's reply naming the address and AS it sits on; the case header shows Sam under Also here.](docs/images/comments-light.png) | ![The admin Shuttles page in the dark theme: no third-party Shuttles installed yet, the built-in ones collapsed, and the community index with one listed Shuttle, example-lookup, opened at How to install with the Dockerfile that adds it to the backend image.](docs/images/shuttles-dark.png) |
| Comments, mentions and who else is here (light) | Third-party Shuttles and the community index (dark) |

## Quick deploy

Each release publishes multi-architecture images (`linux/amd64`, `linux/arm64`) to GitHub Container Registry, `ghcr.io/therealnightmare/nightloom-backend` and `ghcr.io/therealnightmare/nightloom-web`, so a server only downloads them. On a Linux server with Docker and a DNS name pointing at it:

```sh
git clone --branch v0.8.0 https://github.com/TheRealNightmare/nightloom.git && cd nightloom
make secrets ARGS="--domain nightloom.example.org --acme-email you@example.org"
make deploy-pull && make up
make create-admin email=you@example.org name="Your Name"
```

[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) covers the requirements, HTTPS with Caddy or Cloudflare Tunnel, backups, upgrades and Raspberry Pi hosts. Releases are listed on the [releases page](https://github.com/TheRealNightmare/nightloom/releases) and in the [changelog](CHANGELOG.md).

## Quick start (developers)

With [uv](https://docs.astral.sh/uv/), [Node.js](https://nodejs.org/) 26 LTS (with [Corepack](https://github.com/nodejs/corepack) for pnpm) and `make` installed:

```sh
make install       # install the Python dependencies
make web-install   # install the web dependencies (pnpm)
make deps-up       # start PostgreSQL, Valkey and Neo4j (Docker), needed by the tests
make check-all     # lint, type-check and test everything
make api           # run the API at http://127.0.0.1:8000/api/docs
make web-dev       # in a second terminal: the UI at http://127.0.0.1:5173
```

With [Docker](https://docs.docker.com/get-started/get-docker/) and Docker Compose you can run the whole stack (web UI, API, PostgreSQL, Neo4j, Valkey and S3-compatible object storage):

```sh
cp .env.example .env   # then change the passwords
make up                # start everything (waits until healthy)
make create-admin email=you@example.org name="Your Name"   # first admin; prompts for a password
```

Then open <http://127.0.0.1:8080> and sign in with the admin you just created.

To run Nightloom on a server with HTTPS, generated secrets and backups, follow [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

There is no public sign-up: the first admin is created from the command line, and admins add everyone else on the *Users* page.

See [CONTRIBUTING.md](CONTRIBUTING.md#development-setup) for the full development setup and [Running the stack](CONTRIBUTING.md#running-the-stack).

## Features

- **Cases with a purpose.** Every investigation states why it exists and on what legal basis; owners, editors and viewers; every action in a tamper-evident audit log.
- **The investigation graph.** Entities and relationships with provenance and Admiralty ratings, in 2D or 3D, with filters, a timeline, a map, saved views and a day-by-day change log.
- **Twenty-six Shuttles** that collect public data: DNS, certificates, registration data, routing, open ports, archives, companies, public code, breaches and, where a case allows it, people's public profiles. Twenty only ask third parties, four visit a site where the case allows it, two scan targets the case has verified. [The list](docs/user-guide.md#available-shuttles).
- **Automation.** Scan profiles, auto-pivot through infrastructure, patterns (playbooks of Shuttle steps), scheduled runs, Certificate Transparency monitoring with lookalike watches, and a result cache.
- **Evidence.** Files and screenshots kept with a case, each named by its SHA-256, with a hash-chained chain of custody and evidence bundles that check themselves.
- **Interoperability.** Exports to JSON, GraphML, CSV, STIX 2.1, MISP and PDF; STIX import you review first; signed webhooks; pushes to MISP and OpenCTI. Person data is redacted unless an owner includes it with a reason.
- **An AI analyst with your own key.** Case summaries, an agent that proposes lookups, and finding entities in pasted text in any language, Bangla included, with each user's own provider or a local model. It never sends a case's person-related data.
- **Working together.** Comments with @mentions, live updates and who else has a case open, and a [browser extension](apps/extension/README.md) that sends the page you are on to a case.
- **Your own Shuttles.** Install third-party Shuttles; each stays off until an admin enables it. Authors list theirs in the [community index](registry/README.md).

Planned: **Ariadne's Thread**, finding how two entities are connected. See the [roadmap](docs/ROADMAP.md).

## Using Nightloom

Sign in, create a case with its purpose and legal basis, add a domain, company or address you already know, and run Shuttles on it from the side panel; the graph grows as they find things. The [user guide](docs/user-guide.md) walks through every step: cases, Shuttles, filters and the timeline, exports, scan profiles, verified domains and active Shuttles, saved views, graph controls and the 3D view.

## Tech stack

| Layer | Technology |
| --- | --- |
| API | Python 3.12, FastAPI |
| Background jobs | Celery + Valkey (Redis-compatible) |
| Graph store | Neo4j |
| Relational store | PostgreSQL (users, cases, jobs, audit log) |
| Evidence files | S3-compatible object storage (SeaweedFS by default) |
| Web UI | React, Vite, TypeScript, Sigma.js, three.js (3D view) |
| Self-hosting | Docker Compose |

## Repository layout

```text
apps/
  api/        FastAPI backend
  worker/     Celery worker that runs Shuttles and background tasks
  web/        React frontend
  extension/  Browser extension (Chrome, Edge, Brave, Firefox)
packages/
  core/       Entity model, normalization, relationship rules
  sdk/        Shuttle SDK
shuttles/     Built-in Shuttles (plugins), one package each
registry/     Community index of third-party Shuttles
deploy/       Docker Compose stack (development, production, small hosts)
scripts/      Backups, version tooling, repository setup
docs/         Documentation
```

## Documentation

Start at the [documentation index](docs/README.md). The most used pages:

- [User guide](docs/user-guide.md): working in Nightloom
- [Deployment](docs/DEPLOYMENT.md): installing, upgrading, backups
- [Architecture](docs/architecture/README.md): how each part works inside
- [Ethics and acceptable use](ETHICS.md)
- [Contributing](CONTRIBUTING.md), including writing a Shuttle
- [Changelog](CHANGELOG.md) and [roadmap](docs/ROADMAP.md)

## Responsible use

Nightloom is for lawful investigation of **public** information — security research, attack-surface management, journalism and education. It must not be used for stalking, harassment, doxxing or bypassing access controls. Read [ETHICS.md](ETHICS.md) before using or contributing.

## License

Licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE](NOTICE).
