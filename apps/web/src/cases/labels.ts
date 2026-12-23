import { newLookalikes, newThings } from "./certificateText";
import type { AuditEvent, CaseRole, CaseStatus, LegalBasis, Member } from "../api/cases";

export const ETHICS_DOC_URL = "https://github.com/TheRealNightmare/nightloom/blob/main/ETHICS.md";

export const LEGAL_BASIS_LABELS: Record<LegalBasis, string> = {
  owned_assets: "Owned assets",
  authorized_engagement: "Authorized engagement",
  threat_intelligence: "Threat intelligence",
  journalism: "Journalism",
  academic_research: "Academic research",
  self_assessment: "Self-assessment",
  other: "Other",
};

/** One line per legal basis, shown under the select. */
export const LEGAL_BASIS_HELP: Record<LegalBasis, string> = {
  owned_assets: "Infrastructure you or your organization own or operate.",
  authorized_engagement:
    "An assessment you are contracted or otherwise authorized to perform — name it in the note.",
  threat_intelligence: "Tracking malicious infrastructure and campaigns, not private individuals.",
  journalism: "Reporting in the public interest.",
  academic_research: "Research under your institution's ethics and legal rules.",
  self_assessment: "Your own online footprint or that of your own organization.",
  other: "Another lawful basis — explain it in the note.",
};

export const STATUS_LABELS: Record<CaseStatus, string> = {
  open: "Open",
  closed: "Closed",
  archived: "Archived",
};

export const CASE_ROLE_LABELS: Record<CaseRole, string> = {
  owner: "Owner",
  editor: "Editor",
  viewer: "Viewer",
};

/** Field names as they appear in `case.update` events. */
const FIELD_LABELS: Record<string, string> = {
  title: "title",
  description: "description",
  purpose: "purpose",
  legal_basis: "legal basis",
  legal_basis_note: "legal basis note",
  allow_person_entities: "person entities setting",
  allow_auto_pivot: "auto-pivot setting",
  allow_site_visits: "website visits setting",
  ai_local_only: "local AI models setting",
  retention_days: "retention period",
};

const CAPABILITY_LABELS: Record<string, string> = {
  read: "read the case",
  edit: "edit the case",
  run_shuttles: "run Shuttles",
  read_audit: "read the case activity",
  manage: "manage the case",
};

const FAILURE_REASONS: Record<string, string> = {
  last_owner: "the case must keep an owner",
  not_found: "no such user or member",
  confirm_title_mismatch: "the title did not match",
  too_many_runs: "two runs already in progress",
  auto_pivot_disabled: "auto-pivot is off for this case",
  site_visits_disabled: "website visits are off for this case",
};

/** "a, b and c". */
export function joinWords(words: string[]): string {
  if (words.length <= 1) return words.join("");
  return `${words.slice(0, -1).join(", ")} and ${words.at(-1) ?? ""}`;
}

function text(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

function roleLabel(value: unknown): string {
  return typeof value === "string" && value in CASE_ROLE_LABELS
    ? CASE_ROLE_LABELS[value as CaseRole].toLowerCase()
    : "an unknown role";
}

function withReason(label: string, reason: string | null): string {
  return reason === null ? label : `${label} — reason: ${reason}`;
}

/**
 * What a case audit event says, after the actor's name: "created the case",
 * "changed purpose — reason: …". `members` resolves user IDs to names.
 */
export function describeEvent(event: AuditEvent, members: readonly Member[] = []): string {
  const { details, outcome } = event;
  const failed = outcome !== "success";
  const failure = text(details["reason"]);
  const failureNote =
    failure !== null && failure in FAILURE_REASONS ? ` (${FAILURE_REASONS[failure] ?? ""})` : "";
  const member = () =>
    members.find((m) => m.user_id === event.target_id)?.display_name ?? "a former member";
  const onSelf = event.target_id !== null && event.target_id === event.actor_user_id;

  switch (event.action) {
    case "case.create": {
      const base = "created the case";
      return details["allow_person_entities"] === true
        ? withReason(
            `${base} with person entities allowed`,
            text(details["person_entities_reason"]),
          )
        : base;
    }
    case "case.update": {
      const fields = Array.isArray(details["fields"])
        ? details["fields"].map((f) => FIELD_LABELS[String(f)] ?? String(f))
        : [];
      const label = fields.length > 0 ? `changed ${joinWords(fields)}` : "changed the case";
      return withReason(label, text(details["change_reason"]));
    }
    case "case.status_change": {
      const to = text(details["to"]);
      if (to === "closed") return "closed the case";
      if (to === "archived") return "archived the case";
      if (to === "open") return "reopened the case";
      return "changed the case's status";
    }
    case "case.delete":
      return failed ? `tried to delete the case${failureNote}` : "deleted the case";
    case "case.member_add":
      return failed
        ? `tried to add a member${failureNote}`
        : `added ${member()} as ${roleLabel(details["role"])}`;
    case "case.member_update":
      return failed
        ? `tried to change a member's role${failureNote}`
        : `changed ${onSelf ? "their own" : `${member()}'s`} role from ${roleLabel(details["from"])} to ${roleLabel(details["to"])}`;
    case "case.member_remove":
      if (failed) return `tried to remove a member${failureNote}`;
      return details["self"] === true
        ? "left the case"
        : `removed ${member()} (${roleLabel(details["role"])})`;
    // Only the view's ID is recorded (names may be person-related).
    case "view.create":
      return "saved a graph view";
    case "view.update":
      return "changed a saved graph view";
    case "view.delete":
      return "deleted a saved graph view";
    case "result_cache.clear":
      return "cleared the case's cached Shuttle results";
    case "scan_run.create": {
      const name = text(details["profile_name"]) ?? "a profile";
      if (failed) return `tried to run ${name}${failureNote}`;
      const count = typeof details["jobs"] === "number" ? details["jobs"] : null;
      const verb =
        details["pivot"] === true
          ? `started a pivot with ${name}`
          : typeof details["schedule"] === "string"
            ? `ran ${name} on schedule`
            : `ran ${name}`;
      return count === null ? verb : `${verb} (${String(count)} job${count === 1 ? "" : "s"})`;
    }
    case "scan_run.cancel":
      return "cancelled a profile run";
    case "scan_schedule.create": {
      const name = text(details["profile_name"]) ?? "a profile";
      const every = details["every"] === "weekly" ? "weekly" : "daily";
      return `scheduled ${name} to run ${every}`;
    }
    case "scan_schedule.update": {
      const name = text(details["profile_name"]) ?? "a profile";
      return details["enabled"] === false
        ? `paused the scheduled run of ${name}`
        : `resumed the scheduled run of ${name}`;
    }
    case "scan_schedule.delete":
      return `removed the scheduled run of ${text(details["profile_name"]) ?? "a profile"}`;
    case "ownership.create":
      return `added ${text(details["domain"]) ?? "a domain"} to verify`;
    case "ownership.delete":
      return `removed the verified domain ${text(details["domain"]) ?? ""}`.trimEnd();
    case "ownership.check": {
      const domain = text(details["domain"]) ?? "a domain";
      return failed ? `did not find the proof for ${domain}` : `verified ${domain}`;
    }
    case "ownership.revoke":
      return `revoked ${text(details["domain"]) ?? "a domain"}: its proof is gone`;
    case "ownership.expire":
      return `let the verification of ${text(details["domain"]) ?? "a domain"} expire`;
    case "ct_watch.create":
    case "ct_watch.delete": {
      const verb = event.action === "ct_watch.create" ? "started" : "stopped";
      const domain = text(details["domain"]) ?? "a domain";
      return details["kind"] === "keyword"
        ? `${verb} watching certificates for lookalikes of ${domain}`
        : `${verb} watching ${domain} for new certificates`;
    }
    case "ct_alert.create": {
      const domain = text(details["domain"]) ?? "a domain";
      if (details["kind"] === "keyword") {
        const names = typeof details["names"] === "number" ? details["names"] : 0;
        return `found ${newLookalikes(names)} of ${domain}`;
      }
      const certificates =
        typeof details["certificates"] === "number" ? details["certificates"] : 0;
      const names = typeof details["names"] === "number" ? details["names"] : 0;
      return `found ${newThings(certificates, names)} for ${domain}`;
    }
    case "ct_alert.acknowledge": {
      const count = typeof details["alerts"] === "number" ? details["alerts"] : 1;
      return `marked ${String(count)} certificate alert${count === 1 ? "" : "s"} seen`;
    }
    case "ai_summary.create":
    case "ai_agent.ask":
    case "ai_extraction.create": {
      // The preset and model, never a key, a question or an answer.
      const model = text(details["model"]);
      const where = details["local"] === true ? "a local model" : (text(details["host"]) ?? "AI");
      const used = model === null ? "" : ` (${model})`;
      if (event.action === "ai_agent.ask") return `asked the agent a question with ${where}${used}`;
      if (event.action === "ai_extraction.create") {
        return `asked ${where} to find names in pasted text${used}`;
      }
      return `asked ${where} for a case summary${used}`;
    }
    case "evidence.upload":
    case "evidence.remove": {
      const sha = text(details["sha256"]);
      const verb =
        event.action === "evidence.upload" ? "kept a file as evidence" : "removed a file";
      return sha === null ? verb : `${verb} (SHA-256 ${sha.slice(0, 12)}…)`;
    }
    case "evidence.export": {
      const count = typeof details["items"] === "number" ? details["items"] : null;
      const files = count === null ? "" : ` of ${String(count)} ${count === 1 ? "file" : "files"}`;
      const sha = text(details["bundle_sha256"]);
      return `downloaded an evidence bundle${files}${sha === null ? "" : ` (SHA-256 ${sha.slice(0, 12)}…)`}`;
    }
    case "comment.create": {
      const mentions = typeof details["mentions"] === "number" ? details["mentions"] : 0;
      const verb =
        details["reply"] === true ? "replied to a comment thread" : "commented on an entity";
      return mentions > 0
        ? `${verb}, mentioning ${String(mentions)} ${mentions === 1 ? "member" : "members"}`
        : verb;
    }
    case "comment.update":
      return "edited a comment";
    case "comment.delete":
      return details["own"] === false ? "deleted a member's comment" : "deleted a comment";
    case "comment_thread.resolve":
      return "resolved a comment thread";
    case "comment_thread.reopen":
      return "reopened a comment thread";
    case "authz.denied": {
      if (details["reason"] === "not_a_member") return "was refused access (not a member)";
      if (details["reason"] === "not_view_creator") {
        return "was refused: only a view's creator or an owner may change it";
      }
      const required = text(details["required"]);
      const what = required === null ? null : (CAPABILITY_LABELS[required] ?? required);
      return what === null ? "was refused an action" : `was refused: needs permission to ${what}`;
    }
    default:
      return event.action;
  }
}

export function actorName(event: AuditEvent): string {
  return event.actor_label ?? "Someone";
}
