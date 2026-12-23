import { useAuth } from "../auth/context";
import { usePresence } from "../live/bus";

const SHOWN = 5;

function initialOf(name: string): string {
  return (name.trim().charAt(0) || "?").toUpperCase();
}

/** The other members who have this case open right now. */
export function Presence({ caseId }: { caseId: string }) {
  const { state } = useAuth();
  const me = state.status === "signed_in" ? state.user.id : null;
  const others = usePresence(caseId).filter((person) => person.user_id !== me);
  if (others.length === 0) return null;
  const names = others.map((person) => person.display_name);
  const extra = others.length - SHOWN;
  return (
    <span className="presence" role="status" aria-label={`Also here: ${names.join(", ")}`}>
      <span className="presence__label" aria-hidden="true">
        Also here
      </span>
      <span className="presence__people" aria-hidden="true">
        {others.slice(0, SHOWN).map((person) => (
          <span
            key={person.user_id}
            className="avatar presence__avatar"
            title={person.display_name}
          >
            {initialOf(person.display_name)}
          </span>
        ))}
        {extra > 0 && <span className="presence__more">+{extra}</span>}
      </span>
    </span>
  );
}
