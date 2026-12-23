"""What can be recorded in the audit log.

``action`` is stored as plain text and validated against :class:`AuditAction`
in code, so adding an action needs no migration.
"""

from enum import StrEnum


class AuditAction(StrEnum):
    """Every action the audit log knows about."""

    AUTH_LOGIN = "auth.login"
    AUTH_LOGOUT = "auth.logout"
    AUTH_PASSWORD_CHANGE = "auth.password_change"  # noqa: S105 - an action name
    AUTH_RATE_LIMITED = "auth.rate_limited"
    USER_CREATE = "user.create"
    USER_UPDATE = "user.update"
    USER_SESSIONS_REVOKE = "user.sessions_revoke"
    USER_PASSWORD_RESET = "user.password_reset"  # noqa: S105 - an action name
    AUTHZ_DENIED = "authz.denied"
    AUDIT_VERIFY = "audit.verify"
    CASE_CREATE = "case.create"
    CASE_UPDATE = "case.update"
    CASE_STATUS_CHANGE = "case.status_change"
    CASE_DELETE = "case.delete"
    CASE_MEMBER_ADD = "case.member_add"
    CASE_MEMBER_UPDATE = "case.member_update"
    CASE_MEMBER_REMOVE = "case.member_remove"
    # Removing a deleted case's graph from Neo4j, after the case row is gone.
    CASE_GRAPH_DELETE = "case.graph_delete"
    # Exporting a case's graph (JSON, GraphML or CSV); never the exported values.
    CASE_EXPORT = "case.export"
    CASE_IMPORT = "case.import"
    ENTITY_CREATE = "entity.create"
    ENTITY_DELETE = "entity.delete"
    RELATIONSHIP_CREATE = "relationship.create"
    # Saved graph views: only the case and the view's ID (names may be person-related).
    VIEW_CREATE = "view.create"
    VIEW_UPDATE = "view.update"
    VIEW_DELETE = "view.delete"
    # Shuttle jobs: queued by a user, cancelled by a user, finished by the worker.
    JOB_CREATE = "job.create"
    JOB_CANCEL = "job.cancel"
    JOB_FINISH = "job.finish"
    # Clearing cached Shuttle results: an admin (all, or one Shuttle's) or a
    # case owner (that case's). Only counts and the Shuttle name are recorded.
    RESULT_CACHE_CLEAR = "result_cache.clear"
    # Scan profiles (admins) and profile runs (editors and owners).
    SCAN_PROFILE_CREATE = "scan_profile.create"
    SCAN_PROFILE_UPDATE = "scan_profile.update"
    SCAN_PROFILE_DELETE = "scan_profile.delete"
    # Patterns: analysts and admins save their own; admins may delete shared ones.
    PATTERN_CREATE = "pattern.create"
    PATTERN_UPDATE = "pattern.update"
    PATTERN_DELETE = "pattern.delete"
    SCAN_RUN_CREATE = "scan_run.create"
    SCAN_RUN_CANCEL = "scan_run.cancel"
    SCAN_SCHEDULE_CREATE = "scan_schedule.create"
    SCAN_SCHEDULE_UPDATE = "scan_schedule.update"
    SCAN_SCHEDULE_DELETE = "scan_schedule.delete"
    # Ownership verification: owners add and remove domains; the worker checks
    # them (system:ownership-check), revokes ones whose proof disappeared and
    # expires them after 30 days.
    OWNERSHIP_CREATE = "ownership.create"
    OWNERSHIP_DELETE = "ownership.delete"
    OWNERSHIP_CHECK = "ownership.check"
    OWNERSHIP_REVOKE = "ownership.revoke"
    OWNERSHIP_EXPIRE = "ownership.expire"
    # Certificate Transparency monitoring: owners add and remove watched
    # domains; the worker (system:ct-monitor) queues their hourly crt.sh jobs
    # (job.create) and records alerts; editors and owners mark alerts seen.
    CT_WATCH_CREATE = "ct_watch.create"
    CT_WATCH_DELETE = "ct_watch.delete"
    CT_ALERT_CREATE = "ct_alert.create"
    CT_ALERT_ACKNOWLEDGE = "ct_alert.acknowledge"
    # AI providers: each user adds, changes and removes their own (the key is
    # never recorded, only its preset, host and model); the worker
    # (system:ai-test) records each connection test.
    AI_PROVIDER_CREATE = "ai_provider.create"
    AI_PROVIDER_UPDATE = "ai_provider.update"
    AI_PROVIDER_DELETE = "ai_provider.delete"
    AI_PROVIDER_TEST = "ai_provider.test"
    AI_SUMMARY_CREATE = "ai_summary.create"
    AI_AGENT_ASK = "ai_agent.ask"
    AI_EXTRACTION_CREATE = "ai_extraction.create"
    # Webhooks: case owners add, change (events, format, paused, secret) and delete them.
    WEBHOOK_CREATE = "webhook.create"
    WEBHOOK_UPDATE = "webhook.update"
    WEBHOOK_DELETE = "webhook.delete"
    # MISP: admins connect servers; case owners push cases to them.
    MISP_SERVER_CREATE = "misp_server.create"
    MISP_SERVER_UPDATE = "misp_server.update"
    MISP_SERVER_DELETE = "misp_server.delete"
    OPENCTI_SERVER_CREATE = "opencti_server.create"
    OPENCTI_SERVER_UPDATE = "opencti_server.update"
    OPENCTI_SERVER_DELETE = "opencti_server.delete"
    CASE_PUSH = "case.push"
    # Comments on entities (never their text).
    COMMENT_CREATE = "comment.create"
    COMMENT_UPDATE = "comment.update"
    COMMENT_DELETE = "comment.delete"
    COMMENT_THREAD_RESOLVE = "comment_thread.resolve"
    COMMENT_THREAD_REOPEN = "comment_thread.reopen"
    EVIDENCE_UPLOAD = "evidence.upload"
    EVIDENCE_REMOVE = "evidence.remove"
    EVIDENCE_EXPORT = "evidence.export"
    API_TOKEN_CREATE = "api_token.create"  # noqa: S105 - an action name
    API_TOKEN_DELETE = "api_token.delete"  # noqa: S105 - an action name
    # Third-party Shuttles enabled by an admin, and the registry index.
    SHUTTLE_APPROVE = "shuttle.approve"
    SHUTTLE_REVOKE = "shuttle.revoke"
    SHUTTLE_INDEX_UPDATE = "shuttle_index.update"


class AuditOutcome(StrEnum):
    """How the action ended. Also enforced by a CHECK constraint."""

    SUCCESS = "success"
    FAILURE = "failure"
    DENIED = "denied"


class TargetType(StrEnum):
    """What an event's ``target_id`` refers to."""

    USER = "user"
    CASE = "case"
    ENTITY = "entity"
    RELATIONSHIP = "relationship"
    JOB = "job"
    VIEW = "view"
    SCAN_PROFILE = "scan_profile"
    SCAN_RUN = "scan_run"
    PATTERN = "pattern"
    WEBHOOK = "webhook"
    MISP_SERVER = "misp_server"
    OPENCTI_SERVER = "opencti_server"
    COMMENT = "comment"
    COMMENT_THREAD = "comment_thread"
    API_TOKEN = "api_token"  # noqa: S105 - a target type
    SCAN_SCHEDULE = "scan_schedule"
    OWNERSHIP = "ownership"
    CT_WATCH = "ct_watch"
    SHUTTLE = "shuttle"
    CT_ALERT = "ct_alert"
    AI_PROVIDER = "ai_provider"
    AI_SUMMARY = "ai_summary"
    AI_AGENT = "ai_agent"
    AI_EXTRACTION = "ai_extraction"
    EVIDENCE = "evidence"
