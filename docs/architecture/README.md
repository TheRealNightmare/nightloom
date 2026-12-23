# Architecture

How Nightloom works inside, one page per part. Start with the [overview](overview.md).

- **[Overview](overview.md)**: How Nightloom is put together: its services, the choices behind them, and the rules every part follows.
- **[Web UI](web-ui.md)**: The React app: pages, the graph views and the interface rules they follow.
- **[Accounts, cases and the audit log](access.md)**: Who can sign in and do what, how cases and their members work, and how every action is recorded.
- **[Data model](data-model.md)**: Entities, relationships, how they are keyed and where they come from, and the change log.
- **[Exports and imports](import-export.md)**: Taking a case out (JSON, GraphML, CSV, STIX 2.1, MISP, PDF) and bringing STIX bundles in.
- **[Shuttles](shuttles.md)**: The plugin contract every Shuttle follows, the guarded HTTP client, the registry, website visits and third-party Shuttles.
- **[Built-in Shuttles](built-in-shuttles.md)**: What each Shuttle that ships with Nightloom asks, keeps and leaves out.
- **[Jobs and automation](jobs.md)**: How Shuttle runs are queued and run, and everything that starts them for you: scan profiles, auto-pivot, patterns, schedules and certificate monitoring, plus ownership verification for active scans.
- **[Integrations](integrations.md)**: Telling other tools what a case found: webhooks, and pushes to MISP and OpenCTI.
- **[Collaboration](collaboration.md)**: Working on a case together: comments and mentions, live updates and presence, and the browser extension with its API tokens.
- **[AI](ai.md)**: Each user's own model provider, and the features that use it: case summaries, the agent and finding entities in text.
- **[Evidence and chain of custody](evidence.md)**: Files kept with a case, each named by its hash, with a chain of custody that checks itself.

Deploying and running Nightloom is in [DEPLOYMENT.md](../DEPLOYMENT.md); writing a Shuttle is in [CONTRIBUTING.md](../../CONTRIBUTING.md#writing-a-shuttle); what Nightloom will and won't do is in [ETHICS.md](../../ETHICS.md).
