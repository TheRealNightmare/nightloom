/** Messages for errors from the patterns API. */
import {
  ConflictError,
  ForbiddenError,
  NetworkError,
  NotFoundError,
  RequestTimeoutError,
  ValidationError,
} from "../api/client";

export const PATTERN_NOT_FOUND_MESSAGE = "This pattern no longer exists, or is no longer shared.";
export const PATTERN_FORBIDDEN_MESSAGE = "Only the person who saved this pattern can change it.";

/** Plain text for an error from `/patterns`: the server's own wording where it is safe. */
export function describePatternError(error: unknown): string {
  if (error instanceof ValidationError) return error.messages.map((m) => m.message).join(" ");
  if (error instanceof ConflictError) return error.message;
  if (error instanceof ForbiddenError) return error.detail ?? PATTERN_FORBIDDEN_MESSAGE;
  if (error instanceof NotFoundError) return PATTERN_NOT_FOUND_MESSAGE;
  if (error instanceof NetworkError) return "Nightloom could not be reached. Try again.";
  if (error instanceof RequestTimeoutError) return "Nightloom took too long to answer. Try again.";
  return "Something went wrong. Try again.";
}
