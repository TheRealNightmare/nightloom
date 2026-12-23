# Nightloom

[![Latest release](https://img.shields.io/github/v/release/TheRealNightmare/nightloom?sort=semver)](https://github.com/TheRealNightmare/nightloom/releases/latest)
[![License: Apache-2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE)
[![CI](https://github.com/TheRealNightmare/nightloom/actions/workflows/ci.yml/badge.svg)](https://github.com/TheRealNightmare/nightloom/actions/workflows/ci.yml)

**Every thread, woven into the full picture.**

![A Nightloom case graph in the dark theme: knots for domains, IP addresses, netblocks, ASNs, URLs and an organization, joined by threads, with the graph toolbar above and the legend of entity types beside it.](docs/images/graph-2d-dark.png)

Nightloom is an open-source, self-hosted OSINT tool that collects **public** information and maps it as an interactive investigation graph. Start from a domain, IP address, organization or other entity, let Nightloom pivot through public data sources, and explore how everything connects — with provenance, evidence and an audit trail for every finding.

> **Status: 0.8.0.** Cases, the investigation graph with a timeline, a map and a change log, an AI analyst with each user's own model provider (case summaries, an agent that proposes lookups, and finding entities in pasted text in any language, Bangla included), twenty-six Shuttles (twenty passive, four that visit a site where the case allows it, two active on verified targets) covering infrastructure, organizations, breaches, public code and, where a case allows it, people's public profiles, evidence files with a hash-chained chain of custody and self-checking evidence bundles, STIX 2.1 import and export, MISP and PDF case reports, patterns (playbooks of Shuttle steps), signed webhooks and pushing cases to MISP and OpenCTI, comments with @mentions and live updates with presence, a browser extension, third-party Shuttles that an admin enables, screenshots kept as evidence, Certificate Transparency monitoring (with lookalike keyword watches), scheduled profile runs, scan profiles, auto-pivot, a result cache, ownership verification, user management, the audit log and production deployment work today; the other [planned features](#planned-features) do not exist yet. See the [changelog](CHANGELOG.md) and the [roadmap](docs/ROADMAP.md).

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

## Using Nightloom

1. **Sign in** at <http://127.0.0.1:8080> with an account an admin created for you. The first time, you sign in with the temporary password the admin gave you and must choose your own password (12–128 characters) before anything else opens.
2. **Create a case** (admins and analysts): *Cases → New case*. Every case needs a **purpose** (30–2,000 characters: why it exists and what question it answers) and a **legal basis** (owned assets, authorized engagement, threat intelligence, journalism, academic research, self-assessment or other), and you confirm that it follows the [ethics policy](ETHICS.md). An *authorized engagement* or *other* basis also needs a note naming the engagement or explaining the basis. Person entities are off by default; turning them on needs a written reason.
3. **Add what you already know.** An empty case's *Graph* tab shows three first steps and asks *What do you want to look into?*: type a domain, an IP address, a company or an email address, and Nightloom recognises which it is (you can change it). *Add and look it up* adds it and runs the matching built-in profile (*Quick domain recon* for a domain, *IP / network context* for an address); *Just add it* only adds it. Later, selecting an entity shows *What next?* at the top of its side panel, with *Look it up* as the one obvious step. Otherwise, editors and owners of an open case choose *Add entity* (or *More types…* in an empty case), pick a type (for example *Domain*) and type a value. Nightloom stores it in its canonical form, so `Example.ORG.` and `example.org` are the same entity. *Add relationship* (under *More* on the graph toolbar, with *View*, *Jobs* and *Export*) connects two entities with one of the relationship types allowed for that pair. Click an entity to see its key, provenance and connections, or delete it. Person-related types (email, person, phone, …) are only available in cases that allow person entities.
4. **Run Shuttles.** Shuttles collect for you. Add a domain (say `example.org`), click it, and under *Run Shuttle* in the side panel choose **Run DNS records**. A bar above the graph says what is happening (*Looking up example.org with dns.*) and, once it is done, what it found (*Done: 1 lookup added 6 entities and 6 relationships.*) with a link to what changed. The *Jobs* panel (*Details* in that bar, or *More → Jobs*) shows the job queued, then running, then succeeded (or why it failed), with what it created; you can cancel it while it runs. Running a Shuttle again on the same entity soon after reuses its recent results instead of asking the source again (DNS for an hour, crt.sh, RIPEstat and InternetDB for a day, RDAP and the Wayback Machine for a week); such a job says *From cache · fetched …*, and *Run fresh* on it (or unticking *Use recent results* before a run) asks the source again. See [The result cache](docs/ARCHITECTURE.md#the-result-cache). The graph then reloads with the domain's IP addresses, name servers, mail exchangers and CNAME aliases, highlighted for a moment, and the domain's TXT, SPF, DMARC, SOA and CAA records appear under *Properties*. The DNS Shuttle only asks public resolvers (Cloudflare and Quad9 by default, `NIGHTLOOM_DNS_RESOLVERS`), never your server's own, and refuses internal names such as `printer.local`; see [The DNS Shuttle](docs/ARCHITECTURE.md#the-dns-shuttle). **Run Certificate Transparency (crt.sh)** on the same domain adds the subdomains public TLS certificates were issued for and the most recent certificates, with `COVERS` links to the names they cover; it can take a few minutes for a large domain, and its job shows notes such as how many names it dropped (email addresses, IP addresses, names outside the domain). See [The crt.sh Shuttle](docs/ARCHITECTURE.md#the-crtsh-shuttle). **Run Registration data (RDAP)** adds the domain's registration and expiry dates, status and registrar under *Properties*, with the registrar (and an organization registrant) linked by `REGISTERED_BY`; on an IP address it adds the registered network (`WITHIN`) and the organization that `OWNS` it. It never keeps people's names, email addresses, phone numbers or postal addresses; see [The RDAP Shuttle](docs/ARCHITECTURE.md#the-rdap-shuttle). **Run Routing and ASN (RIPEstat)** on an IP address adds the announced prefix that covers it (`WITHIN`), the ASes that originate it (`ANNOUNCED_BY`) and the organizations that hold them (`OWNS`); on an ASN it adds the prefixes it announces. The holder organization is the same node as RDAP's when both name it the same way; see [The RIPEstat Shuttle](docs/ARCHITECTURE.md#the-ripestat-shuttle). **Run Open ports and exposures (Shodan InternetDB)** on a public IPv4 address adds the ports Shodan's scans found open as Services (`RUNS_ON`), the hostnames it saw as Domains (`RESOLVES_TO`, rated lower because they may be stale), and the software (CPEs), known vulnerabilities (CVE IDs) and tags under *Properties*. It reads Shodan's data and never contacts the address. InternetDB is free for non-commercial use only; the *Run Shuttle* panel shows that condition. See [The InternetDB Shuttle](docs/ARCHITECTURE.md#the-internetdb-shuttle). **Run Reverse DNS (PTR)** on a public address (or a netblock of up to 256 addresses) adds the names its PTR records give as Domains (`HAS_PTR`); a name that resolves back to the address also gets `RESOLVES_TO` and a higher rating, and the relationship's note says whether it was forward-confirmed. See [The reverse DNS Shuttle](docs/ARCHITECTURE.md#the-reverse-dns-shuttle).
5. **Narrow the view.** *Filters* (on the graph) keeps only some entities: data sources (added by hand, or each Shuttle by name), sensitivity, when they were seen (last 24 hours, 7 or 30 days, or a range of dates), minimum confidence, minimum Admiralty reliability (A–E) and credibility (1–5), *focus* (only what is one to three relationships away from the selected entity) and *hide isolated entities*; the legend shows and hides types. A relationship is drawn only when both its ends are. A line such as *Showing 120 of 1,340 entities · 3 filters active* has *Clear all*. Filters are part of the page's address, so a filtered view can be shared as a link and survives a reload. *Timeline* on the graph toolbar opens a strip under the graph with a bar per day, week, month or year (whichever fits the case in at most 60 bars) counting the entities first seen then; click a bar, drag across several or use the arrow keys and <kbd>Enter</kbd> (<kbd>Shift</kbd> to extend) to set *when they were seen* to those days, and *Show all times* to clear it. The selected entity's first-to-last sighting is drawn under the bars, and the strip stays open until you close it. When an entity has more than 25 neighbours of one type that are connected to nothing else (say 312 archived URLs of a domain), they are drawn as one dashed group node (*312 URLs*); click it to expand it, and *Collapse* in the side panel folds it again. Search still finds entities inside a group: picking one expands its group and selects it. *Map* opens a world map under the graph with the countries the shown entities are registered in (a netblock's or ASN's country from RDAP, an organization's from GLEIF or Wikidata), shaded by how many, and Location entities as points; it follows the filters and the timeline, and choosing a country (on the map or in the list beside it) selects its entities in the graph. The outlines come with Nightloom, so no map server sees your case.
6. **Export.** *Export* (under *More* on the graph toolbar) downloads the case as JSON (everything, with provenance), GraphML (for Gephi, yEd or Cytoscape), CSV (a ZIP with `entities.csv`, `relationships.csv` and a README), a STIX 2.1 bundle (for OpenCTI, MISP and other threat-intelligence platforms), a MISP event (never marked for IDS) or a **PDF report** for people who don't use Nightloom (key findings first, a picture of the graph, the evidence and an appendix). Any member may export. Person-related data is **redacted by default**: people, email addresses and the other person-related types keep their type, but their values become `[redacted]` and their keys pseudonyms that still connect their relationships. Case owners can include person-related data by giving a reason, which is recorded in the case's activity. Exports are limited to 100,000 entities and to 10 per user every 10 minutes; see [Exports](docs/ARCHITECTURE.md#exports).
7. **Work in the case.** Owners add colleagues by email as owner, editor or viewer (*Members*), everyone sees what jobs and editors added or changed in the graph, day by day, for a time window or one entity (*Changes*), editors and owners see who did what (*Activity*), and owners change the purpose or legal basis (which asks for a reason) and close, archive or delete the case (*Settings*).

### Scan profiles and auto-pivot

**Run a profile or pattern** (above *Run a Shuttle* in the side panel, or after selecting several entities with Ctrl/⌘+click or Shift+drag) runs several Shuttles on up to 25 entities at once: *Quick domain recon*, *Deep domain recon*, *IP / network context*, *Exposure check*, or a profile an admin added on the *Profiles* page. The run queues its jobs a few at a time, within your limit of five, and the *Jobs* panel shows its progress (*7 of 12 done · 2 running · 3 waiting*), its jobs and *Cancel run*. See [Scan profiles and runs](docs/ARCHITECTURE.md#scan-profiles-and-runs).

Where a case owner has turned on **Allow auto-pivot** in the case's *Settings*, **Pivot from here** next to *Run on …* runs the profile, then runs it again on the domains, addresses and other infrastructure it finds: up to 2 hops, 200 jobs and 500 new entities, never through people or organizations. The *Jobs* panel shows how many new entities it found and which hop it reached. See [Auto-pivot](docs/ARCHITECTURE.md#auto-pivot).

### Verified domains and active Shuttles

Passive Shuttles only ask third parties. **Active** Shuttles touch the target itself, so they run only on what a case has proven it controls. A case owner adds a domain in *Settings → Verified domains*, publishes the proof Nightloom gives (a DNS TXT record at `_nightloom-challenge.<domain>`, or a file at `https://<domain>/.well-known/nightloom-verification.txt`) and clicks *Check now*. A verified domain covers its subdomains and the addresses it resolves to for 30 days; Nightloom checks the proof again every day and revokes the verification if it disappears. See [Ownership verification](docs/ARCHITECTURE.md#ownership-verification).

**Patterns** are playbooks you can reuse (user menu → *Patterns*): steps that run Shuttles one after another, each on the entities you start it on or on what earlier steps found, for example a domain's DNS and certificates, then the DNS of the names found, then what is open on the addresses found. Three are built in; analysts and admins save their own and can share them with everyone. Choose one in *Run a profile or pattern*; each step starts when the one before has finished. Steps after the first never run Shuttles that look for people or visit websites. See [Patterns](docs/ARCHITECTURE.md#patterns).

**Scheduled runs.** A case owner can repeat a profile run: in *Run a profile or pattern* (an entity's details or a selection), choose *Repeat: Every day* or *Every week* and *Schedule*. Each run asks the sources again, in that owner's name and within their limits, and what it adds or changes shows on the *Changes* tab. *Settings → Scheduled runs* lists them with what the last run changed, why one did not run, and *Pause*, *Resume* and *Remove*. See [Scheduled monitoring](docs/ARCHITECTURE.md#scheduled-monitoring).

**Certificate monitoring.** In *Settings → Certificate monitoring* a case owner watches domains of the graph. Every hour Nightloom runs a crt.sh job for each (in that owner's name, without the cache); new certificates and names are added to the graph and shown as an alert on the Graph tab, where *Show in graph* highlights them and editors and owners mark them seen. The first check only records what exists. See [Certificate Transparency monitoring](docs/ARCHITECTURE.md#certificate-transparency-monitoring).

On a verified domain, **Run Web server headers and TLS** records which security headers the site sends, its server software, TLS version and certificate; on one of its addresses, **Run Common open ports** tries 20 common TCP ports, four at a time, and adds the open ones as Services. Neither sends more than a browser opening the site would, or more than a connect-and-close. See [The active Shuttles](docs/ARCHITECTURE.md#the-active-shuttles).

### Saved views

A saved view is a named snapshot of how a case's graph looks: the camera (position, zoom and rotation), the filters, the expanded groups and the pinned entities. *Views* on the graph toolbar (or <kbd>V</kbd> with the graph focused) lists the case's views with who saved them and when; *Apply* shows one. Applying replaces your own pins with the view's (they become your layout), sets its filters and moves the camera there; *Undo* in the message that follows brings back what you had. Entities the case no longer has are skipped.

Editors and owners of an open case save the current view (*Save current view…*, a name of up to 80 characters, unique in the case) and a view's creator or an owner can *Update with current view*, *Rename* or *Delete* it from its *⋯* menu. *Copy link* copies an address that opens the case graph with the view applied (`…/graph?view=<id>`); it works for every member of the case, viewers included. A case has at most 50 views.

Only members can see a case, admins included. The rules are described in [Cases](docs/ARCHITECTURE.md#cases).

### Graph controls

Drag an entity to move it: it stays **pinned** where you drop it (a thin brass ring and a pin by its label), and the automatic layout leaves it there. Your pins are saved for you alone, per case, so viewers can arrange their own view too, also in closed and archived cases. Unpin from the side panel, the entity's menu (right-click or long press) or *View → Unpin all*; the entity then glides back into the layout. Long labels are shortened on the canvas only (a certificate shows its subject's common name, or `c73e72dd…41a3`); the side panel and the search use the full value.

| To | Mouse | Trackpad | Touch | Keyboard (graph focused) |
| --- | --- | --- | --- | --- |
| Select an entity | click | click | tap | <kbd>Tab</kbd> to it, <kbd>Enter</kbd> |
| Add to / remove from the selection | <kbd>Ctrl</kbd>/<kbd>⌘</kbd>+click | <kbd>Ctrl</kbd>/<kbd>⌘</kbd>+click | | |
| Select everything in a rectangle | <kbd>Shift</kbd>+drag on empty space | <kbd>Shift</kbd>+drag | | |
| Move an entity (and pin it) | drag it; dragging a selected entity moves the whole selection | drag it | drag it | <kbd>P</kbd> to pin, then <kbd>Shift</kbd>+arrows (10 px) |
| Pin or unpin | side panel, or right-click → *Pin* / *Unpin* | side panel | long press → *Pin* / *Unpin* | <kbd>P</kbd> |
| Pan | drag empty space | two-finger scroll | one-finger drag | arrow keys |
| Zoom (toward the pointer) | wheel | pinch | pinch | <kbd>+</kbd> / <kbd>−</kbd> |
| Rotate | <kbd>Alt</kbd>+drag or right-drag on empty space; ⟲ / ⟳ buttons (15°) | <kbd>Option</kbd>+drag (macOS); twist (Safari) | two-finger twist | <kbd>Q</kbd> / <kbd>E</kbd> (15°) |
| Reset zoom, position and rotation | *Reset view* button | *Reset view* | *Reset view* | <kbd>0</kbd> |
| Leave the entity, then clear the selection | click empty space | | tap empty space | <kbd>Esc</kbd> |
| Entity menu (pin, select neighbours, hide its type) | right-click | two-finger click | long press | |
| Saved views of the case | *Views* button | | | <kbd>V</kbd> |
| All shortcuts | *?* button | | | <kbd>?</kbd> |

A trackpad's two-finger scroll pans and a mouse wheel zooms. Browsers do not say which device sent a scroll, so Nightloom guesses from the scroll's shape; if it guesses wrong for your device, choose *View → Scroll wheel → Zoom* or *Pan*. *View → Minimap* shows an overview in the bottom-right corner (on by default above 60 entities): click or drag in it to move there. Keyboard focus moves through the entities in reading order (top-left to bottom-right) and a screen reader hears each one ("Domain www.example.org, 3 neighbours, pinned"); <kbd>Tab</kbd> past the last one leaves the graph.

### The 3D view

*3D* on the graph toolbar shows the same graph in space: the same layout, pins, selection, filters and groups, so switching back and forth keeps your place (the camera looks at the same area). The choice is part of the page's address (`?mode=3d`) and remembered in your browser. Knots and threads keep their 2D look; labels are shown for the hovered, selected and focused entities and for the best-connected ones on screen.

**Depth** (next to the switch) chooses what the third axis shows:

- **Time** (the default): when each entity was first seen, oldest at the back. Entities without a first-seen date sit on a separate *Undated* plane in front. A ruler along the depth axis shows the dates.
- **Type**: one layer per entity type, in the legend's order, named on the ruler.
- **Flat**: no depth: the 2D picture in space.

Changing the depth glides the entities to their new places (at once with reduced motion). Dragging an entity in 3D moves it on the plane facing you and pins it, through the same pins as 2D; its depth always follows the depth mode.

| To | Mouse | Trackpad | Touch | Keyboard (graph focused) |
| --- | --- | --- | --- | --- |
| Select an entity | click | click | tap | <kbd>Tab</kbd> to it (nearest first), <kbd>Enter</kbd> |
| Fly to an entity | double-click | double-click | | <kbd>Enter</kbd> (also selects it) |
| Add to / remove from the selection | <kbd>Ctrl</kbd>/<kbd>⌘</kbd>+click | <kbd>Ctrl</kbd>/<kbd>⌘</kbd>+click | | |
| Select everything in a rectangle | <kbd>Shift</kbd>+drag | <kbd>Shift</kbd>+drag | | |
| Move an entity (and pin it) | drag it (a selected one moves the selection) | drag it | drag it | |
| Pin or unpin | side panel, or right-click → *Pin* / *Unpin* | side panel | long press | <kbd>P</kbd> |
| Orbit around the graph | drag empty space | drag | one-finger drag | arrow keys (10°) |
| Pan | right-drag | two-finger scroll | two-finger drag | <kbd>Shift</kbd>+arrows |
| Zoom (toward the pointer) | wheel | pinch | pinch | <kbd>+</kbd> / <kbd>−</kbd> |
| Turn around the vertical axis | ⟲ / ⟳ buttons (15°) | | | <kbd>Q</kbd> / <kbd>E</kbd> (15°) |
| Frame the whole graph | *Reset view* button | | | <kbd>0</kbd> |
| Entity menu, saved views, shortcuts | right-click; *Views*; *?* | | long press | <kbd>V</kbd>; <kbd>?</kbd> |

*View → Scroll wheel* and *View → Minimap* work in 3D too; the minimap shows the graph from the top with the camera's view as a brass outline. The 3D view needs WebGL 2; where it is not available (or the graphics driver resets it) the graph is shown in 2D with a short notice, and 3D comes back by itself once WebGL is restored. Saved views remember 2D or 3D, the 3D camera and the depth.

**Managing users (admins).** *Users* in the top bar lists every account with its role, status, last sign-in and creation date, with a search and role and status filters. *New user* asks for an email, a display name and a role (admin, analyst or viewer); Nightloom generates a temporary password and shows it **once**, with a copy button. Pass it on through a secure channel (not the same email or chat as the address); the user must replace it when they first sign in. On each row you can change the role, deactivate or reactivate the account (deactivating signs the user out everywhere; nobody can remove the last active admin or their own admin role), sign the user out everywhere (*Revoke sessions*), or *Reset password*, which ends all their sessions and shows a new temporary password once. You change your own password from the account menu instead. *Audit log* in the top bar shows every recorded action, newest first, filtered by action, outcome, actor, case ID or dates (UTC); *Details* shows an event's full record, and *Verify chain* checks that no event was changed or removed. See [Authentication](docs/ARCHITECTURE.md#authentication) and [Audit log](docs/ARCHITECTURE.md#audit-log).

### Available Shuttles

| Shuttle | Input | What it does |
| --- | --- | --- |
| `registrable-domain` | Domain | Links a subdomain to its registrable domain (`www.shop.example.co.uk` → `example.co.uk`) using the bundled Public Suffix List; no network. |
| `dns` | Domain | Looks up the domain's public DNS records (A, AAAA, CNAME, MX, NS, TXT, SOA, CAA, DMARC) through public resolvers only. |
| `crtsh` | Domain | Finds subdomains and recent TLS certificates in Certificate Transparency logs via crt.sh (no API key); drops names outside the domain, email addresses and IP addresses. |
| `rdap` | Domain, IP address, Netblock, ASN | Looks up public registration data (RDAP) at the responsible registry, found through IANA's bootstrap registries (no API key): a domain's dates, status, registrar, organization registrant and name servers; an address's or netblock's registered network and owner; an ASN's registration and owner. Keeps only organization names, never contact details. |
| `ripestat` | IP address, Netblock, ASN | Looks up routing data in the RIPE NCC's RIPEstat (no API key): the announced prefix covering an address and its origin ASes; whether a netblock is announced, by whom, and the covering prefix; an ASN's holder and the prefixes it announces (at most 500). AS holders become Organizations. |
| `internetdb` | IP address (public IPv4) | Looks up what Shodan's scans saw on the address in Shodan's InternetDB (no API key): open ports as Services, hostnames as Domains, and CPEs, CVE IDs and tags as properties. Never contacts the address. **Free for non-commercial use only**; a paid product built on this data needs a Shodan license. |
| `gleif` | Organization | Looks up the organization's Legal Entity Identifier (LEI) record at GLEIF (no API key; CC0 data) by its exact legal name, an LEI given as its name, or its `lei` property: the LEI, legal name, jurisdiction, legal form, register number, statuses and country, plus the parent companies and direct subsidiaries reported to GLEIF, linked with `SUBSIDIARY_OF`. Adds nothing when a name matches several companies (the job note lists their LEIs), and never keeps a sole proprietor's (a person's) record or any street address. The side panel links to the record at GLEIF. |
| `wikidata` | Organization, Domain | Looks organizations up in Wikidata (no API key; CC0 data). For an organization (by its exact English name or alias, an item ID such as `Q95` as its name, or its `wikidata_id` or `lei` property): its official websites as Domains it `OWNS`, its country, LEI and industry, and its parent organizations and subsidiaries with `SUBSIDIARY_OF`. For a domain: the organizations whose official website it is. Adds nothing for an ambiguous name, and never keeps items that are people. |
| `github-repos` | Organization | Finds the organization's GitHub account (its `github_login` property, or a search for its name or login) and adds its public repositories, most recently pushed first, with description, language, topics, license, stars and dates (`HAS_REPOSITORY`), and the website on its profile (`OWNS`). An ambiguous name adds nothing. Works without a token; an optional `NIGHTLOOM_GITHUB_TOKEN` raises GitHub's limit. |
| `github-commits` | Repository | Reads the latest 100 commits of a public GitHub repository and adds their authors: GitHub accounts as Usernames and commit email addresses as Emails, `CONTRIBUTED_TO` the repository, and `USES_EMAIL` where GitHub linked them. Leaves out bots and no-reply addresses; never reads names, messages or code. Person-related: runs only in cases that allow it. |
| `github-secrets` | Repository | Scans the lines a public GitHub repository's latest commits added (10, or 30 with a token) for likely secrets in precise formats (cloud, service and API keys, tokens, unencrypted private keys) and adds each as an exposed secret: repository, commit, file and line, with links. Never keeps the secret and never tests it. |
| `github-user` | Username | Reads a username's public GitHub profile: display name, company, website, creation date and counts, as a SocialProfile (`HAS_PROFILE`). Never keeps the photo, location, bio or email address; a username without a platform is linked with a low rating, since the account may be someone else's. Person-related. |
| `gravatar` | Email | Looks up an email address's public Gravatar profile (sending only its SHA-256 hash): display name, job title and company, and the accounts its owner verified on Gravatar (`LINKED_ACCOUNT`). Never keeps the photo, location or description. Person-related. |
| `username-presence` | Username | Asks twelve platforms (GitHub, GitLab, Codeberg, Hacker News, Docker Hub, npm, PyPI, DEV, Lobsters, Keybase, Chess.com, Lichess) whether an account with the name exists, and adds each one found as a SocialProfile (`HAS_PROFILE`) rated C4: a lead, since the same name is often someone else. Reads only whether the account exists. Person-related. |
| `hibp-breaches` | Domain | Lists the published data breaches of the site from Have I Been Pwned's public breach list (no key; CC BY 4.0 data): name, date, number of accounts, kinds of data and whether HIBP verified it, as Breaches linked with `BREACH_OF`. Metadata only. |
| `hibp-account` | Email | Lists the published breaches an email address is in, from Have I Been Pwned with the operator's paid API key (`NIGHTLOOM_HIBP_API_KEY`, see [DEPLOYMENT](docs/DEPLOYMENT.md#breaches-of-an-email-address-optional)), linked with `EXPOSED_IN`. Leaves out sensitive breaches; metadata only. Person-related: runs only in cases that allow it. |
| `reverse-dns` | IP address, Netblock (up to 256 addresses) | Looks up the PTR (reverse DNS) names of a public address, or of every address in a netblock of at most 256 addresses (IPv4 /24, IPv6 /120), through the same public resolvers as `dns`. Each name is checked against forward DNS: one that resolves back to the address gets `RESOLVES_TO` and a higher rating; one that does not is kept lower-rated with a note, since anyone controlling the reverse zone can set any name. Private addresses are skipped. |
| `crtsh-keyword` | Domain | Asks crt.sh for recent, unexpired certificates naming anything that contains the domain's name (`example` for example.org; at least 4 letters) and adds the other domains they name as Domains linked with `LOOKALIKE_OF` (at most 200, a weak lead: a shared word says little). crt.sh is slow for such searches and often times out. Never runs in an auto-pivot. A daily keyword watch (*Certificate monitoring*) runs it for you. |
| `typosquats` | Domain | Makes up to 500 lookalikes of the domain (typos, neighbouring keys, swapped letters, lookalike characters such as `1` for `l` or Cyrillic letters, other suffixes) and asks the same public resolvers as `dns` which are registered (one NS query each). Registered ones become Domains linked with `LOOKALIKE_OF`, the kind of change in the note. Never contacts the domain or the lookalikes, and never runs in an auto-pivot. |
| `http-headers` | Domain (verified) | **Active.** Opens `https://<domain>/` (same-host redirects only) and `http://<domain>/`, headers only: the status, which security headers are sent or missing, `Server` and `X-Powered-By`, HSTS, the TLS version and certificate, and the address and service that answered. |
| `port-check` | IP address (verified) | **Active.** Tries a plain TCP connection to 20 common ports, four at a time, closing each at once without sending anything; open ports become Services. |
| `site-files` | Domain (website visits) | **Visits the site.** Reads `robots.txt`, `security.txt` and the sitemap (at most four requests): the paths and pages they list become URLs, and the domain records whether a `security.txt` exists, its expiry and which kinds of contact it gives (never the contacts). |
| `web-tech` | Domain (website visits) | **Visits the site.** Opens the home page once and recognizes its software (web server, CMS, frameworks, analytics) from headers, cookie names, the generator tag and markers in the page; records the title and the analytics IDs it embeds. |
| `favicon` | Domain (website visits) | **Visits the site.** Finds the icon the home page declares (or `/favicon.ico`), at most three requests, and adds it as a Favicon named by its MurmurHash3, the hash Shodan and FOFA search for; sites that serve the same icon meet on one node, and the side panel links to the same search on Shodan, FOFA and Censys. |
| `screenshot` | Domain, URL (website visits) | **Visits the site** in Nightloom's sandboxed browser (the optional `browser` service, `make up SCREENSHOTS=1`), which has no network of its own: every request the page makes goes through the same checks as other Shuttles. Keeps a screenshot with the case and a perceptual hash; the side panel shows the picture and the case's pages that **look alike** (a copied login page, a staging site). |
| `wayback` | Domain | Lists the pages of the domain and its subdomains that the Internet Archive's Wayback Machine has captured (no API key): URLs with their first capture, last status and a link to the archived copy, and the subdomains that host them. Never contacts the domain. Leaves out other domains and static assets, removes query strings (keeping only parameter names) and drops addresses containing an email address. |

Twenty are passive: they ask third parties and never contact the target (`typosquats`, `crtsh-keyword`, `gleif`, `wikidata`, `gravatar`, `username-presence`, the four GitHub and the two HIBP Shuttles never run in an auto-pivot: the first two would look for every lookalike's own lookalikes, and auto-pivots never follow organizations). `site-files`, `web-tech`, `favicon` and `screenshot` visit the site's public pages like a browser, so they run where a case owner has turned on **Allow website visits** (or on verified domains); they can be in scan profiles but never in auto-pivots. `http-headers` and `port-check` are active and run only on targets the case has verified, one at a time (never in scan profiles or auto-pivots), and their results are never cached. `rdap`, `ripestat`, `gleif`, `wikidata`, `github-repos`, `github-secrets` and `hibp-breaches` have the `organization` sensitivity. `github-commits`, `github-user`, `gravatar`, `hibp-account` and `username-presence` are person-related: they run only in cases whose owner turned on **Allow person entities**. The others are infrastructure-only. `make shuttles` lists what is installed. Shuttles from other packages can be added too; they stay off until an admin enables them (see [Third-party Shuttles](docs/DEPLOYMENT.md#third-party-shuttles)).

## Planned features

- **Graph investigations** — entities and relationships stored in Neo4j and explored in a React + Sigma.js graph UI.
- **Shuttles** — a plugin system; each Shuttle queries one data source and turns results into entities and links. *In since 0.8.0: **third-party Shuttles** from other packages, each off until an admin enables it with a reason (Admin → Shuttles), and a community index of them with install steps ([registry/](registry/README.md)).*
- **Timeline, map, change diffs and scheduled monitoring** — see what changed, when and where.
- **AI analyst** — bring your own API key (OpenAI, Anthropic, Gemini, Mistral, Groq, DeepSeek, OpenRouter or any OpenAI-compatible API) or a local model server such as Ollama. Keys belong to each user only and are encrypted at rest. *In since 0.6.0: providers and keys (account menu → AI providers), **case summaries** and the **case agent** (Graph tab → AI), which never send a case's person-related data, and **finding entities in pasted text** in any language, Bangla included (Graph tab → More → Find entities in text). The agent proposes lookups and the text finder proposes entities: nothing runs or is added until you choose.*
- **Ariadne's Thread** — find how two entities are connected.
- **Evidence capture** — stored artifacts with cryptographic hashes. *In since 0.7.0: files kept with a case (PDF, images, text, email, office documents) and screenshots, each named by its SHA-256, with a hash-chained chain of custody (Case → Evidence). Owners download an **evidence bundle**: one ZIP with the files, a manifest of their hashes, the chain of custody and a small script that checks it all.*
- **Patterns** — reusable investigation playbooks. *In since 0.7.0: steps that run Shuttles one after another, each on what the steps before it found (never on people), three built in, your own saved and shared with your team.*
- **Integrations** — *In since 0.7.0: signed webhooks per case (Slack, Discord or your own service) for new certificate alerts, finished runs and scheduled runs that found something, with counts and a link, never the entities themselves; and **push a case to MISP** as one event (the MISP export, person data redacted by default) to servers an admin connects, updating it on later pushes. *In since 0.8.0: **push a case to OpenCTI** as a STIX 2.1 bundle, imported by OpenCTI's own STIX importer, which merges later pushes into the same objects.*
- **Collaboration** — *In since 0.8.0: **comments on entities**, threads in the side panel where editors and owners discuss what they found and resolve it, with @mentions of the case's members collected in a mentions inbox; and **live updates**: the case header shows who else has the case open, and what others or Shuttles add, remove or comment appears without reloading.*
- **Browser extension** — *In since 0.8.0:* send the page you are on to a case from Chrome or Firefox: its domain and address, entities found in selected text, and a screenshot kept as evidence. It signs in with a personal API token that can do nothing else. See [apps/extension](apps/extension/README.md).
- **Import/export** — STIX 2.1, GraphML, MISP, PDF. *In since 0.7.0: STIX 2.1 export, and STIX import (from OpenCTI, MISP or a Nightloom export: review what a bundle holds, then add what you tick). GraphML export has been there since 0.1. Also a MISP event export and a PDF case report for people who don't use Nightloom.*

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
  worker/     Celery workers
  web/        React frontend
packages/
  core/       Entity model, normalization, relationship rules
  sdk/        Shuttle SDK
shuttles/     Built-in Shuttles (plugins), one package each
deploy/       Docker Compose stack
docs/         Documentation
```

## Documentation

- [Deployment](docs/DEPLOYMENT.md)
- [Changelog](CHANGELOG.md)
- [Releasing](docs/RELEASING.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Roadmap](docs/ROADMAP.md)
- [Ethics and acceptable use](ETHICS.md)
- [Contributing](CONTRIBUTING.md)
- [Security policy](SECURITY.md)
- [Code of conduct](CODE_OF_CONDUCT.md)

## Responsible use

Nightloom is for lawful investigation of **public** information — security research, attack-surface management, journalism and education. It must not be used for stalking, harassment, doxxing or bypassing access controls. Read [ETHICS.md](ETHICS.md) before using or contributing.

## License

Licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE](NOTICE).
