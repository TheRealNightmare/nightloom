# Accounts, cases and the audit log

Who can sign in and do what, how cases and their members work, and how every action is recorded.

## Authentication

The API authenticates browsers with **server-side sessions** (code in [`nightloom_api/auth/`](../../apps/api/src/nightloom_api/auth/)). There is no public registration: the first admin is created with `make create-admin`, and admins create everyone else.

**Sessions.** A successful `POST /api/v1/auth/login` creates a random 256-bit token (`secrets.token_urlsafe(32)`) and sends it only in the `nightloom_session` cookie: `HttpOnly`, `SameSite=Strict`, `Path=/`, and `Secure` in production (or with `NIGHTLOOM_COOKIE_SECURE=true`). PostgreSQL stores only the token's SHA-256 in the `sessions` table, so a leaked table cannot be replayed. A session expires after **24 hours without use** (sliding; `last_seen_at` is written at most once a minute) and, at the latest, **7 days after sign-in**. Expired sessions are deleted when they are next presented and when their user signs in again. Logging out deletes the row. Changing your password signs out your other sessions; deactivating a user or revoking their sessions (admin) signs them out everywhere.

**CSRF.** Login also sets a non-HttpOnly `nightloom_csrf` cookie. Every authenticated `POST`, `PUT`, `PATCH` or `DELETE` must repeat it in the `X-CSRF-Token` header (double submit, constant-time comparison), or it gets `403`. The CSRF token is derived from the session token with a domain-separated SHA-256, so a cookie planted by an attacker (for example from a sibling subdomain) does not match the victim's session. Login itself is exempt. `SameSite=Strict` is a second, independent layer.

**Passwords.** Hashed with Argon2id ([pwdlib](https://github.com/frankie567/pwdlib) on argon2-cffi, its recommended parameters); a hash with outdated parameters is upgraded on the next successful sign-in. The policy is 12–128 characters, not equal to or containing the local part of the user's email (for local parts of three or more characters). Emails are stored trimmed and lower-case, and are unique.

**Roles.** `admin`, `analyst` and `viewer`. Routes use the `current_user` dependency (`401` without a valid session) and `require_role(...)` (`403`, recorded in the [audit log](#audit-log)). Only admins manage users. An admin cannot demote or deactivate themselves, and the last active admin cannot be demoted or deactivated (`409`); concurrent changes are serialized with row locks.

**Brute-force protection.** Failed sign-ins are counted in Valkey, per email (hashed, so Valkey holds no addresses) and per client IP, in 15-minute windows. After **5 failures for an email** or **20 from an IP**, further attempts get `429` with `Retry-After` until the window ends, without checking the password. A successful sign-in resets the email's counter. Every failure returns the same `401 "Invalid email or password."`, and an unknown email still runs a full Argon2 verification, so neither the message nor the timing reveals whether an account exists. Wrong current passwords on `POST /auth/password` count against the same limits. If Valkey is unreachable, sign-in fails closed with `503`.

| Endpoint (under `/api/v1`) | Who | Notes |
| --- | --- | --- |
| `POST /auth/login` | anyone | `{email, password}` → `{user}` and both cookies |
| `POST /auth/logout` | signed in | `204`, clears the cookies |
| `GET /auth/me` | signed in | the current user |
| `POST /auth/password` | signed in | `{current_password, new_password}` → `204` |
| `GET /users`, `POST /users` | admin | list; create with a generated temporary password (`generate_password`, default `true`, returned once as `temporary_password`) or one the admin supplies |
| `PATCH /users/{id}` | admin | `display_name`, `role`, `is_active` |
| `DELETE /users/{id}/sessions` | admin | sign the user out everywhere |
| `POST /users/{id}/password-reset` | admin | new temporary password (returned once), all the user's sessions revoked; `400` for your own account |
| `GET /audit` | admin | the [audit log](#audit-log), newest first |
| `POST /audit/verify` | admin | check the audit log's hash chain |

`/health` and `/ready` stay public. Request validation errors (`422`) never echo the submitted values, so a password cannot be reflected back.

**Why not JWT?** The browser is the only client, and it talks to the API on the same origin. Opaque session tokens checked against PostgreSQL can be revoked instantly (logout, password change, deactivation, admin revocation) and reflect role changes on the next request; a stateless JWT stays valid until it expires unless a server-side denylist is added, which brings back the database lookup without the simplicity. Keeping the token in an HttpOnly cookie also keeps it away from page scripts, whereas a bearer token readable by JavaScript is exposed to any XSS.

**Production safety.** With `NIGHTLOOM_ENV=production`, the API refuses to start while `NIGHTLOOM_DATABASE_URL`, `NIGHTLOOM_NEO4J_PASSWORD`, `NIGHTLOOM_VALKEY_URL`, `NIGHTLOOM_S3_ACCESS_KEY` or `NIGHTLOOM_S3_SECRET_KEY` still contains the `change-me` placeholder. The error names the variables, never their values.

**Hashing off the event loop.** An Argon2 check costs roughly a tenth of a second of CPU. Request handlers never run it on the event loop: `passwords.*_async` hand it to a worker thread, and a shared limiter lets at most `NIGHTLOOM_PASSWORD_HASH_CONCURRENCY` (default 4, at least 1) hashes run at once. Other requests stay responsive during a burst of sign-ins, and a sign-in flood queues for hashing instead of taking every worker thread and CPU core. The CLI keeps the synchronous functions.

**Client IP behind the proxy.** The per-IP limit and each session's recorded `ip` use the client's address. In the Compose stack the browser talks to nginx (`web`), which forwards `/api/` with `X-Real-IP: $remote_addr` and `X-Forwarded-For: $proxy_add_x_forwarded_for` (the client's header with the peer nginx saw appended). uvicorn (`--proxy-headers`) honours forwarding headers only from the addresses in `FORWARDED_ALLOW_IPS`; Compose sets that to exactly the `web` container's address, which is fixed (`NIGHTLOOM_WEB_IP`, default `172.30.0.10`, on the fixed subnet `NIGHTLOOM_NETWORK_SUBNET`, default `172.30.0.0/24`). Docker hands out addresses to every other container only from `NIGHTLOOM_NETWORK_IP_RANGE` (default `172.30.0.128/25`), which excludes the web address, so no other container can ever hold the trusted address, for example after `web` is recreated. uvicorn then takes the right-most address in `X-Forwarded-For` that is not a trusted proxy, which is the one nginx appended, so a value the client forges at the front of the header never wins. Requests that reach the API directly (port 8000) come from an untrusted peer, so their forwarding headers are ignored and the peer address is used. `FORWARDED_ALLOW_IPS` is never `*`: that would let any client choose its own IP and dodge the per-IP limit. Outside Compose, uvicorn's default trusts only `127.0.0.1`; set `FORWARDED_ALLOW_IPS` to your proxy's address when you put another one in front.

**Behind the production edge.** In production ([`deploy/compose.prod.yaml`](../../deploy/compose.prod.yaml), see [DEPLOYMENT.md](../DEPLOYMENT.md)) a second proxy sits in front of nginx, and nginx resolves the client's address before passing it on as above, so the API's side does not change: `FORWARDED_ALLOW_IPS` stays the `web` address only. `NIGHTLOOM_EDGE` selects one of three nginx snippets ([`apps/web/nginx/edge/`](../../apps/web/nginx/edge/)), rendered from the image's envsubst templates:

| `NIGHTLOOM_EDGE` | nginx trusts | Header it reads | Client address seen by nginx |
| --- | --- | --- | --- |
| `none` (default, development) | nobody | none | the TCP peer |
| `caddy` (profile `https`) | only Caddy's fixed address `NIGHTLOOM_CADDY_IP` (default `172.30.0.11`) | `X-Forwarded-For`, `real_ip_recursive on` | the right-most address that is not Caddy's: the client Caddy saw. Caddy is the first hop and trusts no incoming `X-Forwarded-For`, so a spoofed value at the front never wins |
| `cloudflared` (profile `tunnel`) | only cloudflared's fixed address `NIGHTLOOM_CLOUDFLARED_IP` (default `172.30.0.12`) | `CF-Connecting-IP` (set by Cloudflare's edge, which overwrites a client's value) | the client Cloudflare saw |

Both edge addresses are outside `NIGHTLOOM_NETWORK_IP_RANGE`, like the web address, so no other container can take them. A request from any other peer keeps its own address whatever it sends, and an unknown `NIGHTLOOM_EDGE` value makes nginx refuse to start. `X-Forwarded-Proto: https` is likewise passed on only from the trusted edge. [`deploy/tests/nginx-real-ip.sh`](../../deploy/tests/nginx-real-ip.sh) checks all three modes against the built image, and [`test_edge.py`](../../apps/api/tests/integration/test_edge.py) checks the whole chain through a real Caddy (the session's stored IP is the Docker gateway, never a spoofed value, Caddy's or nginx's address).

**Accepted trade-off: email lockout.** Five failed attempts lock an email for the rest of its 15-minute window, whoever made them. Someone who knows a user's email can therefore keep that user from signing in by sending wrong passwords, for at most 15 minutes per five attempts, and must keep doing so to extend it. This is accepted because the per-email limit is the main protection against password guessing spread across many IPs, which the per-IP limit alone cannot stop; the window bounds the harm, and the lock clears by itself when it ends.

### Temporary passwords and the forced change

Admins never choose or see a user's real password. `POST /users` generates a temporary one by default, and `POST /users/{id}/password-reset` generates a new one for an existing user (and revokes all of that user's sessions). The generator ([`passwords.generate_temporary_password`](../../apps/api/src/nightloom_api/auth/passwords.py)) draws 24 symbols with `secrets.choice` from 55 letters and digits without look-alikes (`0 O o 1 l I i`), about 138 bits, shown in six groups of four (`Hk7q-Rmz3-…`, 29 characters), and redraws in the (astronomically unlikely) case that the result breaks the password policy. The password is returned **once**, in the response body with `Cache-Control: no-store`. The database keeps only its Argon2id hash, and it never appears in logs or audit `details`: those record only `credential: "generated"` or `"supplied"` and `change_required`.

Such a user has `users.must_change_password` set (migration `0006_must_change_password`; `false` for existing users). An admin who supplies a password with `generate_password: false` gets the same flag unless they also send `must_change_password: false`. `make create-admin` sets no flag: that admin typed their own password. While the flag is set, `current_session`, which every authenticated route depends on (directly, through `current_user` and `require_role`, or through the case access checks), answers **`403 {"detail": "Choose a new password before you continue.", "code": "password_change_required"}`**. The only routes that use the session without that check (`any_session`) are `GET /auth/me`, `POST /auth/password` and `POST /auth/logout`. The CSRF check still applies to all three. A successful `POST /auth/password` clears the flag in the same transaction as the new hash. Both `/auth/me` and the login response include `must_change_password`, so the web UI knows before it asks for anything else. The refusals are not audited: they are expected on every request until the change, and the change itself is (`auth.password_change` with `change_required: true`).

An admin cannot reset their own password this way (`400`, recorded as `user.password_reset` `failure` with `reason: self_reset`): they change it with their current one, which keeps the rate limit and the proof that it is really them.

## Web authentication flow

The web UI ([`apps/web/src/auth/`](../../apps/web/src/auth/), [`src/api/client.ts`](../../apps/web/src/api/client.ts)) never sees the session token: it lives only in the `HttpOnly` cookie, which the browser sends on every same-origin request (`credentials: "same-origin"`).

- **Start-up.** `AuthProvider` asks `GET /auth/me`. Until it answers, a splash screen is shown (no flash of the sign-in form); `200` shows the app, anything else the sign-in screen.
- **Sign-in.** The form posts to `/auth/login`. The UI shows only fixed messages: *Invalid email or password.* for `401`, *Too many attempts. Try again in N minutes.* for `429` (from `Retry-After`, rounded up), and generic network, timeout and unavailable messages. Server text is never shown, except validation messages (`422`).
- **CSRF.** For every `POST`, `PUT`, `PATCH` and `DELETE` the client reads the `nightloom_csrf` cookie and repeats it in the `X-CSRF-Token` header; `GET` requests carry no header.
- **Session expiry.** A `401` on any request other than sign-in means the session ended (expired, revoked by an admin, or signed out by a password change elsewhere). The client notifies `AuthProvider`, which drops the user and shows the sign-in screen with *Your session has ended. Please sign in again.*
- **Error types.** Besides the sign-in errors, the client turns `403` into `ForbiddenError`, `404` into `NotFoundError` and `409` into `ConflictError` (with the server's message, e.g. the last-owner rule), and `422` into `ValidationError` with one message per field (pydantic's "Value error, " prefix removed). Case calls live in [`src/api/cases.ts`](../../apps/web/src/api/cases.ts), with types mirroring the API's schemas.
- **Sign-out.** Calls `POST /auth/logout`, then clears the local state even if that call fails; an orphaned server session still expires on its own.
- **Forced password change.** When `/auth/me` or the sign-in answer has `must_change_password`, or any request answers `403` with the code `password_change_required` (the client turns it into `PasswordChangeRequiredError` and notifies `AuthProvider`), the auth gate shows a full-page *Choose a new password* screen instead of the app. It reuses the password change form and its checks, asks for the temporary password, and cannot be dismissed; *Sign out* is the only other way out. The address is left alone, so after a successful change the app opens the page that was asked for, and pages that were refused load again.
- **Temporary passwords in the UI.** The *Users* page keeps a generated password only in the state of the one-time panel that shows it (with *Copy* and *It will not be shown again. Share it through a secure channel.*); closing the panel drops it, and it is never logged.
- **Password change.** A modal checks the policy locally (12–128 characters, confirmation matches, differs from the current one), then posts to `/auth/password`; the server checks again, and its validation messages are shown next to the fields. On success the other sessions are signed out and this one stays.

## Audit log

The audit log (code in [`nightloom_api/audit/`](../../apps/api/src/nightloom_api/audit/)) records security-relevant actions in the PostgreSQL table `audit_events`. Only admins can read it.

**What is recorded.** One event per action, with when it happened (`occurred_at`, the database time), who did it (`actor_user_id` and `actor_label`, the actor's email *at that time*, so history survives later changes), from where (`actor_ip`, from `request.client` as described in [Client IP behind the proxy](#authentication)), the request ID, the `action`, the `outcome` (`success`, `failure` or `denied`), what it was done to (`target_type`, `target_id`), a nullable `case_id` (set on every [case](#cases) event, including refused case requests), and a small `details` object.

| Action | Recorded when |
| --- | --- |
| `auth.login` | a sign-in succeeds or fails (unknown email, wrong password, inactive user, over-long password) |
| `auth.logout` | a user signs out |
| `auth.password_change` | a password is changed (`revoked_sessions`, and `change_required: true` when it replaced a temporary password), or the current password given was wrong (a new password that fails the policy is a validation error and is not recorded) |
| `auth.rate_limited` | a sign-in or password change is refused with `429` |
| `user.create`, `user.update`, `user.sessions_revoke` | an admin creates or changes a user or signs them out everywhere, or tries to and fails (`409`, `404`, `422` on create); `user.create` records `credential` (`generated` or `supplied`) and `change_required`, never the password; `user.update` lists each changed field's old and new value. `create-admin` on the command line is recorded with the actor `system:cli`. |
| `user.password_reset` | an admin gives a user a new temporary password: `revoked_sessions`; `failure` with `reason` `self_reset` (`400`) or `not_found` (`404`). Never the password |
| `authz.denied` | a signed-in user is refused by a role check (`403`), with the method, route and roles; or a case request is refused (`404` for non-members, `403` for a missing case capability or a person-related entity in a case that does not allow them), with `case_id` set and a `reason` (`not_a_member`, `missing_capability` or `person_entities_disabled`, the last with the `entity_type`) |
| `audit.verify` | an admin runs the chain verification, with its result |
| `case.create` | a case is created: legal basis, `allow_person_entities`, retention, ethics version and, when person entities are allowed, the `person_entities_reason` |
| `case.update` | case fields change: the changed field **names** only, plus `change_reason` when one was required; never the text of a title, description or purpose |
| `case.status_change` | a case's status changes (`from`, `to`) |
| `case.delete` | a case is deleted (its member count; not its title), or the title confirmation did not match (`failure`) |
| `case.member_add`, `case.member_update`, `case.member_remove` | membership changes (role, or `from`/`to`; `self` on removal), or fails (`409` last owner, `404` unknown user or member); the target is the member's user ID |
| `case.import` | an editor or owner adds entities from an [imported STIX bundle](import-export.md#importing-stix): `format` (`stix`), the bundle's `sha256`, and how many `entities`, `relationships` and `person_entities` were added and `skipped`. Never a value or the file name |
| `case.export` | a member exports the case's graph: `format`, `entities`, `relationships`, `include_person_data`, `redacted_entities` (when redacted) and the owner's `reason` (when person data is included); `failure` with `error` `too_large` (`413`) or `rate_limited` (`429`). Never an exported value |
| `case.push` | a case owner pushes the case to a [MISP](integrations.md#pushing-to-misp) or [OpenCTI](integrations.md#pushing-to-opencti) server: `platform` (`misp` or `opencti`), `server`, `host`, `entities`, `relationships`, `include_person_data`, `redacted_entities` (when redacted) and the owner's `reason` (when person data is included). Never a pushed value |
| `case.graph_delete` | after a case is deleted, its Neo4j graph and its evidence files are removed: `success` with `deleted_nodes` and `deleted_evidence`, or `failure` with the error type (`reason` for the graph, `evidence_error` for the evidence) |
| `entity.create`, `entity.delete` | an entity is added (or a new observation merged into it) or deleted: its `type` and `key`; a graph commit that fails after the event is followed by a `failure` event (`graph_commit_failed`) |
| `relationship.create` | a relationship is added or observed again: its `type`, `source_key` and `target_key` |
| `job.create` | a Shuttle job is queued: `shuttle`, `version`, `mode`, `sensitivity`, the input's `entity_type` and key (hashed for person-related types); `failure` with `too_many_jobs` when the per-user limit refuses it (`429`) |
| `view.create`, `view.update`, `view.delete` | a [saved view](#saved-views) is saved, renamed or replaced, or deleted: the view's ID as the target and the case's ID only, never its name (names may be person-related) or its state |
| `job.cancel` | a job is cancelled: `status_before` and `status` |
| `ownership.create`, `ownership.delete` | a case owner adds a domain to verify (`domain`, `method`) or removes one (`domain`, `status`) |
| `ownership.check` | the worker (`system:ownership-check`) found the proof (`success`) or did not (`failure`, with an `error` code): `domain`, `method`, `status`. Daily re-checks that change nothing are not recorded |
| `ct_watch.create`, `ct_watch.delete` | a case owner starts or stops [watching a domain for new certificates](jobs.md#certificate-transparency-monitoring): `domain` |
| `ct_alert.create` | the worker (`system:ct-monitor`) found new certificates or names for a watched domain: `domain`, `certificates`, `names` (counts), `job_id` |
| `ct_alert.acknowledge` | an editor or owner marked alerts seen: `alerts` (how many) |
| `ai_provider.create`, `ai_provider.update`, `ai_provider.delete` | a user added, changed or removed one of their AI providers: `preset`, `label`, `host`, `model` (and `changed`, the fields changed); never the key or its hint |
| `ai_extraction.create` | a member asked their AI provider to [find names in pasted text](ai.md#finding-entities-in-text): `preset`, `host`, `model`, `local`; never the text |
| `ai_agent.ask` | a member asked the [AI agent](ai.md#the-ai-agent) a question: `preset`, `host`, `model`, `local`; the target is the conversation; never the key, the question or the answer |
| `ai_summary.create` | a member asked for an [AI case summary](ai.md#ai-case-summaries): `preset`, `host`, `model`, `local`; never the key, the data sent or the answer |
| `evidence.upload` | an editor or owner [keeps a file as evidence](evidence.md#evidence-and-chain-of-custody): the item's ID as the target, `sha256`, `size`, `content_type`; never the file name (names may be person-related) or the description |
| `evidence.export` | an owner downloads an [evidence bundle](evidence.md#evidence-and-chain-of-custody): `items`, `included`, `bytes`, `bundle_sha256` and `chosen` (whether only some files were asked for) |
| `evidence.remove` | an owner removes a file: `sha256` (the reason is in the [chain of custody](evidence.md#evidence-and-chain-of-custody)) |
| `ai_provider.test` | the worker (`system:ai-test`) tested a provider: `models` (how many it listed), or `error` (why it failed, never the key) |
| `pattern.create`, `pattern.update`, `pattern.delete` | an analyst or admin saves, changes or deletes a [pattern](jobs.md#patterns): `name`, `shared`, `steps` (a count), `shuttles` and, for a change, `changed`; an admin deleting someone else's shared pattern adds `owner`. Running one is a `scan_run.create` with `pattern: true` and `steps` |
| `webhook.create`, `webhook.update`, `webhook.delete` | a case owner adds, changes (`changed`: `events`, `format`, `enabled`, `secret`) or deletes a [webhook](integrations.md#webhooks): `host`, `format`, `events`, and `enabled` for a change; never the URL's path (Slack and Discord keep a secret there) or the signing secret |
| `misp_server.create`, `misp_server.update`, `misp_server.delete` | an admin connects, changes (`changed`: `name`, `url`, `api_key`, `verify_tls`) or removes a [MISP server](integrations.md#pushing-to-misp): `name`, `host`, `verify_tls`; never the key |
| `opencti_server.create`, `opencti_server.update`, `opencti_server.delete` | the same for an [OpenCTI server](integrations.md#pushing-to-opencti); never the token |
| `comment.create`, `comment.update`, `comment.delete` | an editor or owner [comments on an entity](collaboration.md#comments-and-mentions), replies (`reply: true`), edits their comment or deletes one: the comment's ID as the target, `thread`, `mentions` (a count) and, for a delete, `own` (false when an owner deleted someone else's). Never the comment's text, the entity's key or who was mentioned |
| `comment_thread.resolve`, `comment_thread.reopen` | an editor or owner resolves or reopens a comment thread: the thread's ID as the target |
| `api_token.create`, `api_token.delete` | a user creates or deletes a [personal API token](collaboration.md#browser-extension-and-api-tokens): the token's ID as the target, its name, its prefix and (on create) its lifetime in days; never the token |
| `shuttle.approve`, `shuttle.revoke` | an admin enables or turns off a [third-party Shuttle](shuttles.md#third-party-shuttles): its name as the target, `package`, `version` and (on approve) the `reason` |
| `shuttle_index.update` | an admin uploads the [community index](shuttles.md#third-party-shuttles) (`source: "uploaded"`, `entries`: a count) or asks the worker to read it again (`source`: the URL) |
| `scan_schedule.create`, `scan_schedule.update`, `scan_schedule.delete` | a case owner [schedules a profile run](jobs.md#scheduled-monitoring), pauses or resumes it (`enabled`), or removes it: `profile`, `profile_name`, `every`, `entities` (a count, never the keys). The runs it starts are `scan_run.create` events by `system:scan-schedule` with `schedule` (its ID) |
| `ownership.revoke`, `ownership.expire` | a daily re-check no longer found the proof (or could not reach it three times in a row), or 30 days passed: `domain` |
| `job.finish` | a job ends, recorded by the worker (`system:worker`) in the transaction that sets its final state: `status`, `stats` and a `reason` code; `success` (succeeded or cancelled), `failure`, or `denied` when a guardrail re-checked at execution time stopped it. Never a response, a finding's value or an exception's text |

**What is never recorded.** Passwords, password hashes, session and CSRF tokens, cookies, request bodies and secrets from the configuration. `details` is built from a few named fields, never a whole request body, and passes a sanitizer that drops any key containing `password`, `token`, `secret`, `cookie`, `csrf` or `hash` (case-insensitive, at any depth), cuts strings at 512 characters and replaces a value over 8 KB with a size marker. Entity keys of [person-related types](data-model.md#entity-types) (an email address, a name, a phone number) are recorded only as their SHA-256 (`key_sha256`, `source_key_sha256`, `target_key_sha256`, and a `target_id` of `sha256:<hex>`): audit events outlive the case, and personal data must not survive the case's deletion in a log that can never be edited. A failed sign-in stores no email at all: `actor_label` stays empty and `details` holds only the SHA-256 of the normalized address (`email_sha256`), so repeated attempts can be correlated without keeping typed addresses (or passwords pasted into the email field). That digest is pseudonymous, not anonymous: anyone who already has a candidate address can compute it. Reading the log is not itself recorded.

**Same transaction.** A successful change records its event in the same database transaction, right before the commit, so the change and its event commit or roll back together: a rolled-back change leaves no event. Failures and refusals (failed sign-ins, `429`, `403`, failed admin actions) describe something that did not happen, so they are written in their own short transaction; if that write fails, the error is logged and the client still gets its `401`/`403`/`429`.

**Hash chain.** Each event's `hash` is the SHA-256 of a canonical JSON document of every other column of the row, including `prev_hash` (keys sorted, no whitespace, UTF-8, timestamps as UTC ISO 8601 with microseconds, UUIDs and IP addresses in standard text form). `prev_hash` is the previous event's `hash`, and 64 zeros for the first event. Appends are serialized: inside the transaction the appender takes `pg_advisory_xact_lock` on a fixed key, draws the next ID, reads the latest hash and inserts its row; the lock is held until the transaction ends, so ID order is chain order. `hash` and `prev_hash` are both unique, so the chain cannot fork. Floats in `details` are stored as text, because `jsonb` may rewrite a number's form (`1e100` comes back as an integer) and change the hash.

**Verification.** `POST /api/v1/audit/verify` walks the chain in ID order in batches of 1,000 rows (keyset pagination), recomputes each hash in a worker thread so the event loop is never blocked for long, and returns `{ok, checked, first_bad_id, reason}`: the first event whose `prev_hash` does not match its predecessor (an event was removed or reordered) or whose contents do not match its `hash` (an event was edited). Only one verification runs at a time (a Valkey lock; others get `429`), and each run is itself recorded as `audit.verify`.

**Append-only.** Migration `0003_audit_events` installs a trigger that raises on every `UPDATE`, `DELETE` and `TRUNCATE` of `audit_events`, so neither the application nor a mistaken query can change history. For the same reason the foreign key from `actor_user_id` to `users` is `ON DELETE RESTRICT`: setting it to `NULL` would rewrite the event and break its hash, so a user with audit history can be deactivated but not deleted.

**Listing.** `GET /api/v1/audit` returns events newest first (by ID) as `{items, next_before_id}`; pass `next_before_id` back as `before_id` for the next page. `limit` is 1–200 (default 50). Filters: `action`, `outcome`, `actor_user_id`, `case_id`, `since` (inclusive) and `until` (exclusive), the last two timezone-aware. `prev_hash` and `hash` are left out unless `include_hashes=true`.

**Honest limits.**

- The trigger and the chain stop accidental changes and make edits by the application visible; they do not stop someone with full control of the database. The API's database role owns the table, so it (or a PostgreSQL superuser) can disable the trigger, rewrite events and recompute every later hash, and verification would pass. Cutting off the newest events also leaves a valid, shorter chain. Mitigations for later: periodically anchor the latest hash outside the database (an external append-only store, a signed timestamp, or simply a copy kept by an operator), so a rewritten or shortened chain no longer matches the anchor; and run the API with a role that does not own `audit_events` and has only `INSERT` and `SELECT` on it.
- The log only knows what the API tells it. Actions taken directly in the database, and events whose own-transaction write failed (logged as an error), are not in it.
- Adding a column to `audit_events` changes what is hashed; it will need a format version in the canonical document so older events still verify.

**No foreign key to cases.** `audit_events.case_id` deliberately does not reference `cases`. A case's audit trail must outlive the case (so an admin can still read it with `GET /audit?case_id=...` after deletion), and audit rows can never change, which rules out both `ON DELETE SET NULL` and `CASCADE`.

## Cases

A case is one investigation (code in [`nightloom_api/cases/`](../../apps/api/src/nightloom_api/cases/)). Every case states **why** it exists before anything is collected, as [ETHICS.md](../../ETHICS.md) requires.

| Field | Rules |
| --- | --- |
| `title` | 3–200 characters |
| `description` | optional, at most 5,000 characters |
| `purpose` | **required**, 30–2,000 characters |
| `legal_basis` | **required**, one of the bases below |
| `legal_basis_note` | at most 1,000 characters; **required** for `authorized_engagement` and `other` |
| `ethics_ack_version`, `ethics_ack_at` | creating a case requires `ethics_acknowledged: true`; the server stores the version of ETHICS.md in force (`ETHICS_VERSION`, currently `2026-11`) and the time |
| `allow_person_entities` | default `false`. Turning it on at creation needs a `person_entities_reason` (at least 30 characters), which is stored only in the `case.create` audit event |
| `status` | `open` (default), `closed` or `archived`. Closing sets `closed_at`; reopening clears it; archiving leaves it as it was |
| `retention_days` | optional, 1–3,650. **Not enforced yet**: nothing deletes old case data automatically |
| `created_by`, `created_at`, `updated_at`, `closed_at` | set by the server |

Legal bases: `owned_assets`, `authorized_engagement`, `threat_intelligence`, `journalism`, `academic_research`, `self_assessment`, `other`. The same rules are CHECK constraints in PostgreSQL (migration `0004_cases`), so a bug in the API cannot store a case without them.

**Who may do what.** Only users whose global role is `admin` or `analyst` can create cases; the creator becomes the case's owner. After that, access comes **only** from case membership (`case_members`: one role per user and case):

| Capability | viewer | editor | owner |
| --- | :-: | :-: | :-: |
| Read the case and its member list | ✓ | ✓ | ✓ |
| Change title and description | | ✓ | ✓ |
| Run and cancel Shuttle jobs | | ✓ | ✓ |
| Read the case's audit events | | ✓ | ✓ |
| Export the graph with person data redacted | ✓ | ✓ | ✓ |
| Export person-related data unredacted (with a reason) | | | ✓ |
| Change purpose, legal basis, status, `allow_person_entities`, retention | | | ✓ |
| Add members, change roles, remove others | | | ✓ |
| Delete the case | | | ✓ |
| Leave the case (remove yourself) | ✓ | ✓ | ✓ |

- **Admins have no implicit access.** A global admin who is not a member of a case cannot read or change it, like anyone else. Case data stays with the people working on the case; admins manage accounts, not investigations.
- **Global viewers are always case viewers.** They can only be added with the `viewer` case role (`422` otherwise), and if a member's global role is later changed to `viewer`, their case role is treated as `viewer` everywhere.
- **404, not 403, for outsiders.** A user who is not a member gets `404 Case not found.` for every case route, exactly as for a case that does not exist, so case IDs reveal nothing. A member without the needed capability gets `403`. Both are recorded as `authz.denied` with the case's ID.
- **At least one owner.** Demoting or removing the last owner (including an owner removing themselves) is refused with `409`. Only active owners whose global role is not `viewer` count, because only they can manage the case. Membership changes lock the case row (`FOR NO KEY UPDATE`) and re-read the caller's role after the lock is granted, so concurrent changes are serialized and cannot both remove "the other" owner.
- **Reasons for sensitive changes.** Changing `purpose`, `legal_basis`, `legal_basis_note` or `allow_person_entities` requires a `change_reason` (10–500 characters), stored in the `case.update` event. Setting a field to the value it already has is not a change.
- **Deletion.** The owner repeats the exact title (`confirm_title`, case-sensitive). The case and its memberships are deleted in one transaction; the audit events stay. **After** that commits, the case's [graph](data-model.md#per-case-graphs) is deleted from Neo4j in batches of 1,000 nodes, so a Neo4j failure can never bring a case back or leave it half-deleted. That step never fails the request (the case is already gone): it is recorded as `case.graph_delete` (`success` or `failure`), and a failure is also logged; nodes left behind are unreachable through the API, and an operator removes them with Cypher (`MATCH (n:Entity {case_id: $id}) DETACH DELETE n`). Its [evidence files](built-in-shuttles.md#the-screenshot-shuttle) (screenshots) are then deleted from the object storage (`cases/<id>/evidence/`), recorded in the same event; files left after a failure are unreachable through the API, and an operator removes them with any S3 client.

| Endpoint (under `/api/v1`) | Who | Notes |
| --- | --- | --- |
| `POST /cases` | admin, analyst | `201`, the caller becomes owner |
| `GET /cases` | signed in | the caller's cases with `my_role`, most recently updated first; `{items, next_cursor}`, pass `next_cursor` as `cursor`; `limit` 1–200 (default 50); filters `status` and `q` (case-insensitive title search; `%`, `_` and `\` match literally) |
| `GET /cases/{id}` | member | |
| `PATCH /cases/{id}` | editor, owner | editors: `title`, `description`; owners: every field |
| `DELETE /cases/{id}` | owner | body `{confirm_title}`; `204`, or `422` if it does not match |
| `GET /cases/{id}/members` | member | owners first |
| `PUT /cases/{id}/members` | owner | `{email, role}`: adds an active user (`201`) or changes their role (`200`); unknown or inactive email: `404 No active user with that email.` |
| `DELETE /cases/{id}/members/{user_id}` | owner, or the member themselves | `204`; `409` for the last owner |
| `GET /cases/{id}/audit` | editor, owner | the case's audit events, paged and filtered like `GET /audit` (without `actor_user_id`, `case_id` and hashes) |

The case's graph has its own endpoints, listed under [Per-case graphs](data-model.md#per-case-graphs).

### Personal layouts

Each member arranges their own view of a case's graph: the entities they pinned, and where (code in [`nightloom_api/layouts/`](../../apps/api/src/nightloom_api/layouts/), migration `0007_graph_layouts`). One row per user and case in `graph_layouts`: `case_id` and `user_id` (the primary key, both foreign keys with `ON DELETE CASCADE`, so a layout goes with its case or its user), `positions` (JSONB, entity key → `[x, y]` in graph coordinates, default `{}`) and `updated_at`.

| Endpoint (under `/api/v1`) | Who | Notes |
| --- | --- | --- |
| `GET /cases/{id}/layout` | member | `{positions, updated_at}`; `{}` and `null` when the caller has none. Keys of entities the case no longer has are left out (checked against Neo4j on each read; `503` if it is down) |
| `PUT /cases/{id}/layout` | member | `{positions}` replaces the caller's layout; `204` |

- **A personal preference, not case data.** Both need only the `read` capability, so viewers have layouts too, and both work whatever the case's status (closed and archived included). A layout changes nothing anyone else sees. Writes are **not audited**. Non-members get `404` like every case route, and the CSRF header is required as for every `PUT`.
- **Validation.** Keys must be canonical entity keys (the same `parse_key` check as the graph routes; group nodes are therefore never saved), each value exactly two finite numbers within ±1,000,000 (strict: no strings or booleans), at most 10,000 entries, and no other fields (`422`, without echoing the input, since a key can be person-related). The body is read with a 1 MiB cap and refused with `413` as soon as it is larger, with or without a `Content-Length`.
- **Rate limit.** At most 60 saves per user per minute, across cases and sessions (a fixed window in Valkey, `nightloom:layout:user:<id>`), then `429` with `Retry-After`. The web client debounces its saves and stays far below this. Reads are not limited.

### Saved views

Named snapshots of how a case's graph looks, shared with the case's members (code in [`nightloom_api/views/`](../../apps/api/src/nightloom_api/views/) and [`routers/views.py`](../../apps/api/src/nightloom_api/routers/views.py), migration `0008_saved_views`; the web side is [`SavedViews.tsx`](../../apps/web/src/cases/graph/SavedViews.tsx) and [`viewSnapshot.ts`](../../apps/web/src/graph/viewSnapshot.ts)). One row per view in `saved_views`: `id`, `case_id` (`ON DELETE CASCADE`, indexed), `name`, `created_by` and `updated_by` (`ON DELETE SET NULL`: a view outlives its author, shown as "a former member"), `state` (JSONB), `created_at`, `updated_at`; a unique index on `(case_id, lower(name))` makes names unique per case ignoring case.

| Endpoint (under `/api/v1`) | Who | Notes |
| --- | --- | --- |
| `GET /cases/{id}/views` | member | `[{id, name, created_by, updated_by, created_at, updated_at}]` by name (authors as `{id, display_name}` or `null`); no state, so the list stays light |
| `GET /cases/{id}/views/{view_id}` | member | the view with its `state`; positions of entities the case no longer has are left out (checked against Neo4j, `503` if it is down) |
| `POST /cases/{id}/views` | `edit` (editors, owners), open case | `{name, state}` → `201` with the view |
| `PATCH /cases/{id}/views/{view_id}` | `edit`, open case, and the view's creator or a case owner | `{name}`, `{state}` or both → the view |
| `DELETE /cases/{id}/views/{view_id}` | as `PATCH` | `204` |

- **Permissions.** Like every case route: non-members get `404` for everything; a member without `edit` (viewers, and global viewers whatever their stored role) gets `403`, recorded as `authz.denied`. Changing someone else's view as an editor is `403` too, recorded with the reason `not_view_creator` and the view's ID; owners may change any view. A creator demoted to viewer can no longer change their views. Writes to a closed or archived case get `409`, as for the graph; reading works whatever the status. A view ID of another case is `404` (`View not found.`). Write routes take the case row lock, so a case cannot be closed or deleted half-way through, and saves in one case are serialized (the count and name checks are exact).
- **State, version 2** (version 1, 2D only, is still accepted and read). Validated with pydantic, unknown fields refused at every level (`422`, without echoing the input). A version-1 state has `"version": 1`, `"mode": "2d"` and no `camera3d` or `depth`:

  ```json
  {
    "version": 2,
    "mode": "3d",
    "camera": {"x": 12.5, "y": -40.0, "ratio": 0.35, "angle": 0.5236},
    "camera3d": {"position": [12.5, -400.0, 300.0], "target": [12.5, -40.0, 0.0], "up": [0.0, 0.0, 1.0]},
    "depth": "time",
    "filters": {
      "hidden_types": ["url"],
      "hidden_sources": ["wayback"],
      "hidden_sensitivities": [],
      "seen": {"kind": "range", "from": "2026-11-01", "to": null},
      "min_confidence": 0.5,
      "min_reliability": "B",
      "min_credibility": 3,
      "focus": {"key": "domain:example.org", "hops": 2},
      "hide_isolated": false
    },
    "groups": {"expanded": ["group:domain:www.example.org|url"]},
    "positions": {"domain:example.org": [0.0, 0.0], "domain:www.example.org": [120.0, 60.0]}
  }
  ```

  `camera` is in graph terms, so it means the same on every screen and whatever the layout of unpinned entities: `x`, `y` are the graph coordinates at the center of the view (finite, ±1,000,000), `ratio` is graph units per screen pixel (1e-6 to 10,000) and `angle` the rotation in radians (±2π). `mode` is `2d` or `3d`; a 3D view's `camera` is its 3D camera seen from the front, so any client can show it in 2D. `camera3d` (optional, views saved in 3D) has a `position`, a `target` (each three finite coordinates within ±1,000,000) and an `up` direction (three numbers in [-1, 1], not all zero); the position must differ from the target. `depth` is `time`, `type` or `flat` (see [3D view](web-ui.md#3d-view)). `filters` is the web's URL filter state as JSON (`seen` is `{"kind": "all"}`, a `preset` of `24h`, `7d` or `30d`, or a `range` of `YYYY-MM-DD` days with open ends; `min_confidence` 0–1; `min_reliability` A–F; `min_credibility` 1–6; `focus.key` a canonical key, `hops` 1–3; at most 100 sources of up to 100 characters; every field defaults to "no filter"). `groups.expanded` holds up to 500 group ids (`group:<canonical key>|<entity type>`). `positions` follows the [personal layout](#personal-layouts) rules (canonical keys, finite, ±1,000,000, at most 10,000). Lists are de-duplicated. Each version is its own model, told apart by `version`; stored version-1 states stay readable and are returned as they were saved.
- **Limits.** `name` is trimmed, 1–80 characters, without control characters (including line and paragraph separators). The body is read with a 1 MiB cap (`413`). At most 50 views per case (`409`, with a message saying to delete one). Writes (save, change, delete) are limited to 30 per user per minute across cases (a fixed window in Valkey, `nightloom:views:user:<id>`, the layout limiter with its own key), then `429` with `Retry-After`; reads are not limited.
- **Audit.** `view.create`, `view.update` and `view.delete`, in the same transaction as the change, with the view's ID as the target and the case's ID; `details` is empty. The name and state are never recorded.
- **Web.** The case Graph tab gives `GraphView` a *Views* menu (through a React context, so the demo has none). `GraphView` captures a snapshot (the mode and depth, the camera from sigma or the 3D view (both the 3D camera and its 2D equivalent), the filters, the expanded groups, the pin store's entities), saved as version 2, and applies one (switching to 3D for a 3D view, with its depth and camera; a version-1 view opens in 2D): filters through the URL like any filter change, the expanded groups, `PinStore.replace` (which the [layout](#personal-layouts) saver then saves as the user's own pins) and, once that is drawn, the camera, animated over 400 ms (at once with `prefers-reduced-motion`). Applying freezes sigma's frame, so the picture stays put while unpinned entities settle. The message after applying offers *Undo* (the snapshot taken just before) until it is dismissed. `?view=<id>` is applied once the graph is drawn and then removed from the URL with a history replace; an unknown or foreign ID only shows a quiet notice.
