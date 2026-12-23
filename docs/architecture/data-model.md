# Data model

The entity model lives in the shared package [`packages/core`](../../packages/core/) (`nightloom-core`, import `nightloom_core`), so the API, the worker and Shuttles validate data the same way. It has no service dependencies and never touches the network.

## Entity types

Each type is a Pydantic model (`nightloom_core.entities`) with a canonical `value` and optional typed `properties`. Every type declares a **sensitivity**. Person-related types can only be added to cases with `allow_person_entities` (see [ETHICS.md](../../ETHICS.md)); the API refuses them otherwise with `403 This case does not allow person-related entities.`, recorded as `authz.denied`.

| Type (`type`) | Neo4j label | Sensitivity | Properties |
| --- | --- | --- | --- |
| `domain` | `Domain` | infrastructure | DNS facts, written by the [DNS Shuttle](built-in-shuttles.md#the-dns-shuttle): `dns_txt`, `dns_spf`, `dns_dmarc`, `dns_mx`, `dns_caa` (lists of at most 50 records of at most 1,000 characters), `dns_soa_primary_ns`, `dns_soa_responsible`, `dns_soa_serial`, `dns_soa_refresh`, `dns_soa_retry`, `dns_soa_expire`, `dns_soa_minimum`; registration data, written by the [RDAP Shuttle](built-in-shuttles.md#the-rdap-shuttle): `registered`, `expires`, `last_changed` (ISO 8601 date-times), `status` (at most 30 EPP statuses), `dnssec_signed`, `registrar`, `registrar_iana_id`, `rdap_server`; archive data, written by the [Wayback Shuttle](built-in-shuttles.md#the-wayback-shuttle): `wayback_first_capture`, `wayback_last_capture`, `wayback_url_count` |
| `ip_address` | `IPAddress` | infrastructure | `scope` (`public` or `private`: not globally routable); exposure data, written by the [InternetDB Shuttle](built-in-shuttles.md#the-internetdb-shuttle): `open_ports` (TCP ports, ascending, at most 200), `cpes` (CPE names, at most 100), `vulns` (CVE IDs, ascending, at most 500), `tags` (at most 50), `internetdb_checked_at`; from the [reverse DNS Shuttle](built-in-shuttles.md#the-reverse-dns-shuttle): `ptr_checked_at` |
| `netblock` | `Netblock` | infrastructure | `name`, `country`, `registry` (the Regional Internet Registry); from RDAP also `handle`, `type` (as the registry names it, e.g. `DIRECT ALLOCATION`), `registered`, `last_changed`, `parent_handle`; from [RIPEstat](built-in-shuttles.md#the-ripestat-shuttle) `announced`, `bgp_first_seen`, `bgp_last_seen`, `iana_block`, `iana_block_description` |
| `asn` | `ASN` | infrastructure | `name`, `country`, `registry`; from RDAP also `handle`, `registered`, `last_changed`; from [RIPEstat](built-in-shuttles.md#the-ripestat-shuttle) `as_name` (the network name in the AS holder), `announced`, `iana_block`, `iana_block_description` |
| `certificate` | `Certificate` | infrastructure | `subject`, `subject_cn`, `issuer`, `serial_number`, `not_before`, `not_after`, `self_signed`, `san_count` (entries in the subjectAltName extension), `crtsh_id` (written by the [crt.sh Shuttle](built-in-shuttles.md#the-crtsh-shuttle)) |
| `url` | `URL` | infrastructure | `status_code`, `title`, `content_type`; archive data, written by the [Wayback Shuttle](built-in-shuttles.md#the-wayback-shuttle): `first_captured`, `last_captured`, `capture_count`, `last_status`, `mimetype`, `archive_url` (only `https://web.archive.org/web/…`), `query_params` (parameter names only, at most 30 of at most 64 characters) |
| `service` | `Service` | infrastructure | `product`, `version`, `banner` |
| `technology` | `Technology` | infrastructure | `version`, `category` |
| `organization` | `Organization` | organization | `country` (of the legal address), `industry`; its LEI record, written by the [GLEIF Shuttle](built-in-shuttles.md#the-gleif-shuttle): `lei`, `legal_name`, `jurisdiction` (ISO 3166-1 or 3166-2, such as `US-DE`), `legal_form`, `registered_as`, `entity_status`, `lei_status`, `gleif_checked_at`; `wikidata_id` and `wikidata_checked_at`, written by the [Wikidata Shuttle](built-in-shuttles.md#the-wikidata-shuttle); `github_login` and `github_checked_at`, written by the [GitHub repositories Shuttle](built-in-shuttles.md#the-github-shuttles) |
| `crypto_wallet` | `CryptoWallet` | organization | |
| `document` | `Document` | organization | `title`, `mime_type`, `sha256` |
| `breach` | `Breach` | organization | `breach_date`, `record_count`, `data_classes` (metadata only, never leaked records); from the [HIBP Shuttles](built-in-shuttles.md#the-have-i-been-pwned-shuttles) also `title`, `added_at`, `verified`, `fabricated`, `spam_list`, `malware` |
| `person` | `Person` | **person** | |
| `email` | `Email` | **person** | |
| `username` | `Username` | **person** | `platform` |
| `phone` | `Phone` | **person** | |
| `social_profile` | `SocialProfile` | **person** | `platform`, `profile_url`; from the profile Shuttles also `display_name`, `company`, `job_title`, `website`, `created_at`, `followers`, `public_repos` (never a photo, location or bio) |
| `location` | `Location` | **person** (a place next to a person is sensitive) | `latitude`, `longitude`, `country` |
| `image` | `Image` | **person** (images can show people) | `mime_type`, `sha256`, `width`, `height` |
| `favicon` | `Favicon` | infrastructure | `sha256`, `md5`, `mime_type`, `size_bytes` (written by the [favicon Shuttle](shuttles.md#website-visits)) |
| `repository` | `Repository` | organization | `description`, `language`, `topics`, `license`, `stars`, `forks`, `fork`, `archived`, `homepage`, `default_branch`, `created_at`, `pushed_at`, `github_checked_at` (written by the [GitHub Shuttles](built-in-shuttles.md#the-github-shuttles)) |
| `secret_exposure` | `SecretExposure` | organization | `kind`, `commit_url`, `file_url`, `committed_at`: where a likely secret was published, never the secret (written by the [exposed secrets Shuttle](built-in-shuttles.md#the-github-shuttles)) |

Properties are flat (strings, numbers, booleans, dates as ISO 8601, lists of strings or of integers), validated per type (unknown fields are refused) and stored on the node with a `prop_` prefix. A later observation overwrites the properties it carries and keeps the others.

## Canonical keys

Every entity has exactly one key, `<type>:<normalized>`, so the same thing found in different spellings becomes one node (`nightloom_core.normalize`). Normalizers are idempotent, and their errors (`NormalizationError`) have short, user-safe messages that never repeat the input; the API returns them as `422`.

| Type | Normalized form |
| --- | --- |
| Domain | trimmed, one trailing dot removed, UTS #46 mapping (lower-case, full-width forms), non-ASCII labels in IDNA 2008 A-label form (`Bücher.example` → `xn--bcher-kva.example`); at least two labels, each 1–63 characters, at most 253 in all, last label not numeric; `_` allowed (`_dmarc`), and a leading `*` label (certificate wildcards). The registrable domain (`www.example.co.uk` → `example.co.uk`) comes from tldextract's **bundled** Public Suffix List snapshot only: no cache directory, no download, ever |
| IP address | IPv4 in dotted decimal. An **IPv4-mapped** IPv6 address (`::ffff:0:0/96`) is the IPv4 host itself and becomes the plain IPv4 address (`::ffff:192.0.2.1`, `::FFFF:c000:201` → `192.0.2.1`), so one host is one node. Every other IPv6 address stays IPv6 in pure-hex RFC 5952 form (lower-case, no leading zeros, the longest run of two or more zero groups as `::`), including the forms that embed IPv4 but are different addresses on the wire: IPv4-compatible `::192.0.2.1` → `::c000:201`, 6to4 `2002:c000:201::1`, NAT64 `64:ff9b::192.0.2.1` → `64:ff9b::c000:201`. The text is built from the address's integer value, never from `ipaddress`'s `str()`, whose output for embedded IPv4 changed between Python 3.12 patch releases; CI checks the keys on 3.12.0, the latest 3.12 and 3.13. Zone IDs refused |
| Netblock | CIDR with host bits cleared (`192.0.2.7/24` → `192.0.2.0/24`); a bare address becomes `/32` or `/128`. An IPv6 network inside `::ffff:0:0/96` with a prefix of 96 or more becomes the equivalent IPv4 network (`::ffff:192.0.2.0/120` → `192.0.2.0/24`); other IPv6 networks use the same pure-hex form |
| ASN | key `asn:64496`, value `AS64496`, from `AS64496`, `as64496` or `64496`; 1–4294967295 |
| Certificate | SHA-256 fingerprint, 64 lower-case hex digits (colon-separated input accepted) |
| URL | `http`, `https` or `ftp` only; scheme lower-case, host by the Domain or IP rules (IPv6 in brackets; an IPv4-mapped host becomes plain IPv4: `http://[::ffff:192.0.2.1]:80/` → `http://192.0.2.1/`), default port removed, fragment dropped, empty path → `/`; path and query kept as they are; embedded credentials refused |
| Service | `ip:port/protocol` (`[ipv6]:port/protocol`, the address by the IP rules), port 1–65535, `tcp` or `udp` |
| Email | dot-atom local part, lower-cased; domain by the Domain rules |
| Phone | E.164 via `phonenumbers` (`+442079460958`), valid numbers only. A number in national format needs an explicit default region (`phone_region` in the API); there is no implicit default |
| CryptoWallet | `btc:<address>` (mainnet base58check P2PKH/P2SH or bech32/bech32m SegWit, checksums verified, bech32 lower-cased) or `eth:0x<40 hex>` (lower-cased) |
| Favicon | the icon's MurmurHash3 as a signed 32-bit decimal number, Shodan's `http.favicon.hash` (`-1010568750`); an unsigned spelling (`3284398546`) or an `mmh3:` prefix is turned into the same value |
| Repository | `<forge>/<owner>/<name>` in lower case (`github.com/example-org/widgets`) on GitHub, GitLab, Codeberg or Bitbucket; web addresses (anything after the name dropped), clone addresses (`.git`, `git@host:owner/name`) and `owner/name` (GitHub) are accepted |
| SecretExposure | `<repository>@<40-hex commit, lower case>/<path>#L<line>`; the path keeps its case and may contain spaces, but no empty, `.` or `..` part, control characters or surrounding spaces |
| Organization, Person, Technology, Location, Username, SocialProfile, Document, Image, Breach | NFKC, trimmed, inner whitespace collapsed (the display value keeps its case); the key is case-folded (`organization:acme corp`) |

`parse_key()` accepts a key only if normalizing its own value gives the key back, so `GET /entities/domain:Example.org` is `422`, not a silent miss.

## Relationships

Relationship types (`nightloom_core.relationships`) have an explicit allow-list of (source type, target type) pairs. Anything else is refused with `422`.

| Type | Source → target |
| --- | --- |
| `HAS_SUBDOMAIN`, `HAS_MX`, `HAS_NS` | Domain → Domain |
| `ALIAS_OF` | Domain → Domain: the source name is a CNAME alias of the target name |
| `RESOLVES_TO` | Domain → IPAddress |
| `HAS_PTR` | IPAddress → Domain: the address's reverse DNS (PTR) records name that host; whether forward DNS confirms it is in the note (`forward_confirmed: true` or `false`) |
| `WITHIN` | IPAddress → Netblock, or Netblock → Netblock (a network inside a larger one) |
| `ANNOUNCED_BY` | Netblock → ASN |
| `COVERS` | Certificate → Domain |
| `PRESENTS` | Service → Certificate |
| `RUNS_ON` | Service → IPAddress |
| `USES` | Domain, URL or Service → Technology |
| `OWNS` | Organization → Domain, Netblock or ASN |
| `HAS_REPOSITORY` | Organization → Repository: its account on a code forge holds the repository |
| `CONTRIBUTED_TO` | Username or Email → Repository: authored commits there (the note says how many, and the latest date) |
| `USES_EMAIL` | Username → Email: the account committed with the address, as the forge linked them |
| `HAS_EXPOSURE` | Repository → SecretExposure: a likely secret was published there (the note: its kind) |
| `HAS_PROFILE` | Username or Email → SocialProfile: the account or address has this public profile |
| `LINKED_ACCOUNT` | SocialProfile → SocialProfile: the profile lists the target as another account of its owner (for Gravatar, one it verified) |
| `BREACH_OF` | Breach → Domain: the breach was of that site |
| `EXPOSED_IN` | Email → Breach: the address is among the breached accounts |
| `SUBSIDIARY_OF` | Organization → Organization: the source is owned by the target (its parent company), as reported in the source's LEI record; the note says `direct parent`, `ultimate parent` or both |
| `HOSTS` | Domain → URL |
| `HAS_FAVICON` | Domain or URL → Favicon: the site serves that icon |
| `LOOKALIKE_OF` | Domain → Domain: the source's name looks like the target's (a typo or lookalike); the kind of change is in the note |
| `REGISTERED_BY` | Domain → Organization |
| `HAS_EMAIL` | Domain → Email |
| `ACCOUNT_OF` | Username, SocialProfile or Email → Person |
| `MENTIONS` | Document → any type |
| `RELATED_TO` | any → any; discouraged, and needs a `note` explaining the link |

Both ends must exist in the same case and be different entities. There is at most one relationship of a type in one direction between two entities; repeating it adds an observation. If a case stops allowing person entities, relationships touching its existing person-related entities are refused (`403`) as well.

## Provenance

Every sighting is an `Observation` (`nightloom_core.provenance`): `source` (`manual`, `import:stix` for an entity added from an [imported STIX bundle](import-export.md#importing-stix), or `shuttle:<name>@<version>`), `observed_at` (timezone-aware), `confidence` (0–1), an Admiralty rating — source reliability `A` (completely reliable) to `E` (unreliable) and `F` (cannot be judged), information credibility `1` (confirmed) to `5` (improbable) and `6` (cannot be judged) — an optional `evidence_ref` and an optional `note` (at most 500 characters).

Observations are merged into the node or relationship they describe, which carries the summary:

| Property | Meaning |
| --- | --- |
| `first_seen` / `last_seen` | earliest and latest `observed_at` (an older observation arriving late moves `first_seen` back) |
| `observation_count` | how many observations were merged |
| `sources` | distinct sources (at most 100) |
| `max_confidence` | the highest confidence seen |
| `last_admiralty`, `note` | of the most recent observation (the note only when it has one) |
| `evidence_refs` | distinct evidence references (at most 100) |

**Manual defaults.** Entities and relationships added through the API are `source: manual` with reliability **B** (the analyst is a usually reliable source for their own case), credibility **2** ("probably true": deliberately entered, but not independently confirmed, so not `1`) and confidence **0.8**. A Shuttle that later observes the same entity adds its own rating; `max_confidence` keeps the best.

## Per-case graphs

Every entity node has the label `:Entity` plus its type's label and the properties `case_id`, `key`, `type`, `value` (the first value seen), `sensitivity` and the provenance summary. Relationships carry `case_id` and the provenance summary.

**Isolation.** The same key in two cases is two nodes. Every query (code in [`nightloom_api/graph/`](../../apps/api/src/nightloom_api/graph/)) matches on `case_id`, and relationships are only created between two nodes of the same case, so one case can never read or change another's graph. Case access itself is checked first, exactly like every other [case route](access.md#cases).

**Schema and constraint choice.** `python -m nightloom_api.graph.schema apply` (idempotent, `IF NOT EXISTS`; `show` lists it) creates:

- `entity_case_key_unique`: a **composite node property uniqueness constraint** on `(:Entity {case_id, key})`. Neo4j Community Edition supports it (only node *key* and property *existence* constraints are Enterprise-only), so no combined `scoped_key` property is needed: the two natural properties stay separate and queryable, and the constraint's backing range index serves every `MERGE`/`MATCH` by `(case_id, key)`. Because existence constraints are not available, the writing code always sets both properties.
- `entity_case_id` on `(:Entity {case_id})`, for whole-case reads and deletion, and `entity_case_type` on `(:Entity {case_id, type})`, for type filters.

**Queries are parameterized.** Values, keys and case IDs are always query parameters. Labels and relationship types are parameters too (Cypher's dynamic `$(...)` syntax), and only after they have been checked against `EntityType` and `RelationType`. No user-supplied text is ever formatted into a query.

**Writes and the audit log.** A graph change and its audit event live in two databases. A write takes the case row lock for the whole request (so the case cannot be closed or deleted half-way), runs the Neo4j transaction, records and commits the audit event in PostgreSQL, and then commits Neo4j. An event is therefore never missing for a change that happened; if the final Neo4j commit fails, a `failure` event (`graph_commit_failed`) follows and the client gets `503`. Writes are not retried, so an unreachable Neo4j gives a quick `503 The graph database is unavailable.` Only the exception type and Neo4j's status code are logged, never keys or values.

| Endpoint (under `/api/v1/cases/{id}`) | Who | Notes |
| --- | --- | --- |
| `POST /entities` | editor, owner; case `open` | `{type, value, properties?, note?, phone_region?}`; `201` new, `200` merged into an existing entity; `422` normalization or property errors; `403` person-related type in a case that does not allow them; `409` case not open |
| `GET /entities/{key}` | member | the entity and its number of `neighbours`; percent-encode the key (`/` included); `422` non-canonical key, `404` unknown |
| `DELETE /entities/{key}` | editor, owner; case `open` | `204`; deletes its relationships too, and their [change log](#change-log) rows |
| `POST /relationships` | editor, owner; case `open` | `{type, source_key, target_key, note?}`; `201` / `200` like entities; `422` unknown endpoint, pair not allowed, missing `RELATED_TO` note |
| `GET /graph` | member | `?types=domain&types=ip_address&limit=2000` (1–10,000): nodes ordered by key, the edges between them (at most five per node), and `truncated` when either limit cut something off |

A closed or archived case's graph is read-only (`409` for every write).

## Schema endpoint

`GET /api/v1/schema` (any signed-in user; `401` otherwise) describes the entity model as data, so clients never keep their own copy of its rules. Everything in it is generated from `nightloom_core` ([`routers/schema.py`](../../apps/api/src/nightloom_api/routers/schema.py)):

| Field | Contents |
| --- | --- |
| `entity_types` | `type`, Neo4j `label`, `display_name`, `sensitivity`, a `hint` describing a valid value and an `example`. Examples use documentation-only values (`www.example.org`, `192.0.2.1`, `AS64496`, …), and the tests check that each one normalizes as its type |
| `relationship_types` | `type`, `note_required`, and every allowed `(source, target)` pair in entity type order |
| `admiralty` | the `reliability` (A–F) and `credibility` (1–6) grades with their meaning |
| `manual_defaults` | what a hand-made observation records: `source` `manual`, reliability, credibility, the combined `admiralty` (`B2`), `confidence` and `note_max_length` |

The answer only changes with a deployment, so it is sent with `Cache-Control: private, max-age=300`. The web unit tests use a copy of it ([`apps/web/src/test/schema.json`](../../apps/web/src/test/schema.json)). An API test fails when that copy drifts. To regenerate it, run `uv run python -m nightloom_api.routers.schema > apps/web/src/test/schema.json`.

## Change log

The graph keeps only the latest state of each entity and relationship (properties are overwritten, sightings summarized). The change log ([`changes/`](../../apps/api/src/nightloom_api/changes), table `graph_changes`, migration `0015_change_log`) is its history: one row for each thing an observation added or changed.

| Kind | When | Row holds |
| --- | --- | --- |
| `entity_added` | an upsert created the node | the entity's key, type and sensitivity |
| `relationship_added` | an upsert created the relationship (a repeat only merges a sighting) | type, source (`entity_key`) and target key and types; `person` sensitivity when either end is |
| `property_changed` | an upsert of an existing node gave a property a different value | the property, `old_value` (null when it had none) and `new_value`, as JSON |

Every row has the observation's `observed_at` (a replay from the [result cache](jobs.md#jobs-and-the-worker) keeps the original fetch time), `recorded_at`, the `source`, and the `job_id` (a Shuttle) or `actor_id` (by hand, `source: manual`). A property a finding leaves out keeps its value and is not a change. When a Shuttle last looked (`*_checked_at`, the ports `port-check` tried, `screenshot_at`) changes on every run and is not tracked (`is_tracked_property`).

- **Writing.** The entity upsert reads the node's properties before setting the new ones (`WITH x, x {.*} AS before`) and returns the tracked ones that differ (`EntityRecord.changes`). The worker adds the rows in the transaction that holds the case's share lock for that finding, right after the graph write; the graph API in the transaction that records the audit event. Like the audit event, a row can be missing if PostgreSQL fails after Neo4j committed; it never describes a write that did not happen.
- **Reading.** `GET /cases/{id}/changes` (members): `since` / `until` (ISO 8601 with a time zone; observed in `[since, until)`), `kind` (repeatable), `entity` (a key: its rows and those of its relationships, from either end), `limit` (1–200, default 50) and `cursor` (the previous page's `next_cursor`, keyset on `(observed_at, id)`). Newest first, with `counts` of each kind for the whole window, not just the page.
- **Showing.** The case's *Changes* tab (see [Web UI](web-ui.md#web-ui)) reads this endpoint.
- **Forgetting.** Deleting an entity deletes its rows and those of its relationships (the audit log keeps the deletion); deleting a case deletes all of them. Person-related values are kept like the graph's own: case members already see them, and they go when the entity does.
