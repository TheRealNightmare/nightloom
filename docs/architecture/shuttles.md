# Shuttles

The plugin contract every Shuttle follows, the guarded HTTP client, the registry, website visits and third-party Shuttles. Each built-in Shuttle has its own section in [Built-in Shuttles](built-in-shuttles.md).

## Shuttle contract

A Shuttle is a plugin that takes **one entity** and yields **findings**: entities and relationships. The contract lives in the Shuttle SDK ([`packages/sdk`](../../packages/sdk/), `nightloom_sdk`); built-in Shuttles live in [`shuttles/`](../../shuttles/). [CONTRIBUTING.md](../../CONTRIBUTING.md#writing-a-shuttle) has a step-by-step guide.

## Metadata

Every Shuttle subclasses `Shuttle` and declares a frozen `ShuttleMeta`, validated when the class is defined and again when the registry loads it:

| Field | Rules |
| --- | --- |
| `name` | lowercase slug (`registrable-domain`), at most 63 characters; unique among installed Shuttles |
| `version` | Semantic Versioning (`1.0.0`); with `name` it forms the provenance source `shuttle:<name>@<version>` |
| `title`, `description` | shown to users |
| `input_types` | entity types it accepts (at least one) |
| `output_entity_types`, `output_relationship_types` | what it may emit (at least one output). Every relationship type must connect at least one pair of its input and output types under the [allow-list](data-model.md#relationships) |
| `mode` | `passive` (third parties only, or computed locally), `visit` (reads the target's public pages like a browser) or `active` (touches the target in other ways). **Visiting Shuttles run where the case's owners [allow website visits](#website-visits), or on verified targets; active Shuttles run only on targets the case has [verified](jobs.md#ownership-verification)**, both checked by the API and again by the worker. Active Shuttles are never cached and cannot be in a scan profile; visiting ones can, and are planned only where the case allows visits. Neither runs in an auto-pivot |
| `sensitivity` | `infrastructure`, `organization` or `person`; at least the [sensitivity](data-model.md#entity-types) of every input and output type, so any person-related type makes it a `person` Shuttle |
| `network` | whether it makes requests; `True` requires a `rate_limit` and is the only way to get `ctx.http` |
| `required_keys` | names of the API keys it needs (none may be supplied yet; `ctx.keys` is empty) |
| `rate_limit` | `{requests, period_seconds}` per destination host |
| `timeout_seconds` | 1–600, default 60 |
| `cache_ttl_seconds` | 0–2,592,000 (30 days), default 0 (never cached): how long a successful run's results may be reused for the same entity (see [The result cache](jobs.md#the-result-cache)). Must be 0 for an `active` Shuttle. Output must depend only on the input entity's type and value |
| `terms_url`, `homepage` | optional `http(s)` URLs |
| `usage_note` | optional conditions of use of the source (e.g. *Free for non-commercial use.*): one line of plain text, at most 300 characters, no control characters, `<` or `>`. `GET /shuttles` returns it and the *Run Shuttle* panel shows it under the description, next to the terms link |
| `default_admiralty`, `default_confidence` | the provenance of its findings (default `F6`, 0.5); a finding may override them |
| `pivots` | default `true`: whether an [auto-pivot](jobs.md#auto-pivot) may plan it. `false` for a Shuttle that turns one entity into many loosely related ones, such as [typosquats](built-in-shuttles.md#the-typosquat-shuttle): following each result with the same Shuttle would multiply the work. It still runs on its own and in scan profiles; `GET /shuttles` returns it and the *Run Shuttle* panel says so |

## Findings

`run(ctx, entity)` is an async generator. Before doing any work it may raise `InputRefusedError(RefusalReason.…)` for an input it will not handle (the DNS Shuttle refuses internal-only names, the reverse DNS Shuttle netblocks over 256 addresses): the job fails with that reason's fixed, user-safe message from the SDK, never the input or other text, and the reason code is recorded in `job.finish`. `entity` is an `EntityInput` (type, canonical value, key, properties) read from the case's graph. It yields:

- `EntityFinding(type, value, properties?, confidence?, admiralty?, note?)`
- `RelationshipFinding(type, source, target, confidence?, admiralty?, note?)`, whose ends are `EntityRef(type, value)`

Values are **raw**: Shuttles never normalize. The worker normalizes everything with `nightloom_core`, so a key is computed in exactly one way.

During a run, a Shuttle that cannot finish for a known reason raises `ShuttleFailedError(FailureReason.…)`: `source_unavailable` (the source did not answer after the Shuttle's retries), `source_invalid_response` (an answer it could not read), `result_too_large` (too large even after narrowing) or `not_covered` (the source has no service for this input, such as no RDAP server for a TLD). Like a refusal, the job fails with the reason's fixed message from the SDK and the reason code is recorded in `job.finish`; findings stored before it are kept. Any other exception ends the job with the generic `The Shuttle failed.` message.

## Context

`ShuttleContext` gives a running Shuttle:

- `logger`: messages prefixed with `[<name>]`;
- `http`: a guarded `httpx.AsyncClient` (below), only when `network=True`;
- `keys`: a read-only mapping of the declared API keys;
- `cancelled` / `raise_if_cancelled()`, and `progress(message)` (one short line, logged);
- `note(message)`: a remark kept with the job (at most 10 of 200 characters, repeats dropped), stored in the job's `stats.notes` and shown in the *Jobs* panel, but not copied into the audit log. Shuttles write fixed text and counts there, never found values or responses.

## The guarded HTTP client

[`nightloom_sdk/http.py`](../../packages/sdk/src/nightloom_sdk/http.py):

- **SSRF guard after DNS resolution.** Each connection resolves the host once and refuses it unless *every* address is globally routable unicast: no private, loopback, link-local, multicast, reserved, unspecified, shared (100.64/10), documentation or site-local addresses, and no IPv6 address whose embedded IPv4 address (IPv4-mapped, 6to4, Teredo, NAT64) would be refused. It then connects to the address it checked, never the name again, so a second DNS answer cannot rebind the connection to an internal host. Unix sockets are refused and proxy environment variables are ignored. The check is a custom httpcore network backend, so it applies to every request and every redirect.
- **Schemes.** `http` and `https` only, for the first request and each redirect (at most 5).
- **Rate limit.** A token bucket per destination host from `rate_limit`: bursts up to `requests`, refilled at `requests / period_seconds`. Each request and each redirect hop takes a token.
- **Response size.** At most 5 MB, counted while streaming: on the bytes received and, for bodies read in full, on the decoded bytes, so a compressed response cannot expand past it. `Accept-Encoding: identity` is sent by default.
- **Identity and time.** `User-Agent: Nightloom/<version> (+https://github.com/TheRealNightmare/nightloom)`; connect timeout 10 s, read/write 30 s.

## Registry

Shuttles register under the entry-point group `nightloom.shuttles`, named after `meta.name`. Discovery is strict: an entry point that fails to load, is not a concrete Shuttle, has invalid metadata, is named differently from its Shuttle or duplicates a name is an error. `python -m nightloom_sdk.registry list` (`make shuttles`) lists what is installed. The API and the worker image install the same set. The registry also records the package and version each entry point came from, which decides whether a Shuttle is built in (see [Third-party Shuttles](#third-party-shuttles)).

**Configuration check.** A Shuttle with settings of its own overrides the class method `check_configuration()` and raises `ShuttleConfigurationError` with an operator-facing message (naming the setting, never printing a secret). The worker runs every installed Shuttle's check when it starts (Celery's `worker_init`) and **refuses to start** if one fails, so a bad setting is one clear error in the log instead of every job failing. `python -m nightloom_sdk.registry check` runs the same checks.

## Website visits

Some Shuttles read a site's own **public pages**, the way a browser or a search engine does (`mode=visit`): a few ordinary `GET` requests, nothing a visitor could not do. The site can see them, so they run only where a case **owner** turned on **Allow website visits** in the case's *Settings* (`cases.allow_site_visits`, off by default, no reason asked, audited through `case.update`, migration `0013_site_visits`), or on a target a [verification](jobs.md#ownership-verification) covers. Elsewhere the API refuses them (`403`, `authz.denied` with reason `site_visits_disabled`) and the worker refuses them again at run time. They may be in a [scan profile](jobs.md#scan-profiles-and-runs) (planned only where the case allows visits; otherwise counted as skipped), never in an [auto-pivot](jobs.md#auto-pivot), and their results are cached like a passive Shuttle's.

[`shuttles/web`](../../shuttles/web/) holds three (the [screenshot Shuttle](built-in-shuttles.md#the-screenshot-shuttle) is a fourth, in its own package), each reading through the guarded client (public addresses only, one request per second), following redirects only **on the same host** (a redirect elsewhere is noted, never followed) and reading at most a fixed number of bytes. Provenance is the site itself, now.

**`site-files`** (*Site files*, input Domain, cached 24 h, A2/0.9). At most four requests: `/robots.txt`; `/.well-known/security.txt` (or `/security.txt`); and the first sitemap `robots.txt` names on the same host, or `/sitemap.xml` (a sitemap index's nested sitemaps are counted, never fetched). The domain gets `site_files_checked_at`, `robots_txt`, `robots_disallow_count`, `sitemap_url_count`, `security_txt` (a file with at least one `Contact`), `security_txt_expires` and `security_txt_contact_kinds` (`email`, `url`, `phone`: the contacts themselves are never stored). The `Disallow`/`Allow` paths without wildcards (at most 50) and the sitemap's pages become URLs the domain `HOSTS` (at most 100 in all), after the [Wayback Shuttle's filtering](built-in-shuttles.md#the-wayback-shuttle): the domain and names under it only, no static files, no query strings or fragments, nothing with an email address or a secret-looking path.

**`web-tech`** (*Web technologies*, input Domain, cached 24 h, B2/0.8). One `GET https://<domain>/` (or `http://` when HTTPS does not answer or its certificate does not verify; a note says which), at most 1 MB read. Software is recognized by about 55 rules on response headers (`Server`, `X-Powered-By`, platform headers such as `cf-ray` or `x-vercel-id`), the *names* of cookies the site sets (never their values), the `generator` meta tag and markers in the page (`/wp-content/`, `/_next/static/`, `ng-version`, script and stylesheet names). The domain gets `web_checked_at`, `web_title`, `web_generator` and `analytics_ids` (Google Analytics `UA-`/`G-`, Tag Manager `GTM-`, Ads `AW-`, AdSense `ca-pub-`: shared IDs often link sites of the same owner); the page becomes a URL the domain `HOSTS` (`status_code`, `title`, `content_type`, without query string), and each recognized technology a Technology with `USES` from the domain and the page.

**`favicon`** (*Favicon hash*, input Domain, cached 24 h, A2/0.95). At most three requests: the home page (`https://`, or `http://` as for `web-tech`; at most 512 KB read), the icon it declares if that is on the same host (`<link rel="icon">` or `shortcut icon` first, then `apple-touch-icon`; one declared icon is tried, and one on another host is noted, never fetched), and `/favicon.ico` if there is none or it cannot be read. An icon embedded as a `data:` address needs no request. An icon over 256 KB, an empty one, or a catch-all HTML page answered with `200` is not hashed. The icon becomes a **Favicon** named by its MurmurHash3 in Shodan's form: the signed 32-bit MurmurHash3 (x86, seed 0) of the file's base64 encoding with a line break every 76 characters, which is what `http.favicon.hash` on Shodan and `icon_hash` on FOFA search for ([`murmur.py`](../../shuttles/web/src/nightloom_shuttle_web/murmur.py), pure Python, checked against the reference `mmh3`). It carries the file's `sha256`, `md5` (older tools and VirusTotal search by it; Censys uses the SHA-256), `mime_type` and `size_bytes`; the domain gets `favicon_checked_at` and `HAS_FAVICON` to it. Sites that serve the same icon share the node, so a copy of a site, a staging server or another site of the same owner appears next to it; the side panel of a Favicon links to the same search on Shodan, FOFA and Censys, opened in the browser only when the analyst clicks. A shared icon is a hint, not proof: popular software ships default icons that many unrelated sites keep.

## Third-party Shuttles

Shuttles do not have to ship with Nightloom: any package that declares one under the `nightloom.shuttles` entry point and is installed in the backend image is found by the [registry](#registry). Nightloom treats those differently from its own ([`shuttle_registry/`](../../apps/api/src/nightloom_api/shuttle_registry), router [`routers/admin_shuttles.py`](../../apps/api/src/nightloom_api/routers/admin_shuttles.py), migration `0030_shuttle_registry`).

- **Built in or not.** A Shuttle is built in when its package is one of the sixteen in [`shuttles/`](../../shuttles/) (`BUILT_IN_PACKAGES`, compared as pip compares names; a test keeps the list in step with the folder), or when it was added without a package (tests). Everything else is third-party.
- **Off until an admin enables it.** A third-party Shuttle without an approval is left out of the registry the API and the worker use, so it is treated as not installed everywhere: `GET /shuttles` does not list it, a job for it is refused as `Unknown Shuttle.`, scan profiles and patterns cannot plan it, and the worker does not run it even for a job queued before it was turned off. An admin enables it under *Admin → Shuttles* with a reason (at least 10 characters), kept in `shuttle_approvals` and the audit log.
- **One approval per installed version.** An approval names the package and version installed when it was given. Upgrading (or swapping) the package turns the Shuttle off again until it is enabled for the new version; the page shows the old approval. Turning one off (`DELETE /admin/shuttles/{name}/approval`) stops new jobs; jobs already running finish.
- **What approval does not do.** Python imports every installed entry point when the API and the worker start (and runs each one's configuration check), so installing a package already runs its import-time code. Approval decides whether jobs run, not whether the code is loaded: install only packages you have read.
- **Where filtering happens.** The API's `get_usable_registry` dependency reads the approvals in a short session of its own, and skips the database entirely when every installed Shuttle is built in. The worker filters the same way when it runs a job, releases or schedules profile runs and answers the AI agent; the reaper and the start-up check see every installed Shuttle.
- **The community index** ([`registry/index.json`](../../registry/index.json), format in [`index.py`](../../apps/api/src/nightloom_api/shuttle_registry/index.py)). A JSON file in this repository that lists third-party Shuttles as their authors describe them: name, package, version, summary, homepage (https), author, license, mode, accepted types and whether it uses the network. It is checked whole (at most 1 MB and 500 entries, every field validated, no unknown fields) and refused whole if anything is wrong. Nothing in it is run or installed: it is a list for admins to read, with the exact install steps for each entry.
- **Reading the index.** *Refresh* (`POST /admin/shuttles/index/refresh`) marks the index `fetching` and queues `nightloom.fetch_shuttle_index`; the API never makes the request. The worker fetches `NIGHTLOOM_SHUTTLE_INDEX_URL` (https only; by default the file on this repository's `main` branch) through the Shuttles' guarded client: public addresses only, no redirects, at most 1 MB. A failure is stored as a word (`http_404`, `invalid`, `not_public`, `too_large`, `timeout`, `network`) and keeps the entries read before. With the setting empty nothing is fetched; admins upload the file instead (`PUT /admin/shuttles/index`), for installations without internet access.
- **Web UI** ([`admin/ShuttlesPage.tsx`](../../apps/web/src/admin/ShuttlesPage.tsx), `/admin/shuttles`, loaded on demand). Third-party Shuttles with their package, mode and state, and *Enable* (with the reason) or *Turn off*; the built-in ones in a collapsed list; the index with each entry's installed version and, for one not installed at that version, a `Dockerfile` that adds it to the backend image of the running release.
