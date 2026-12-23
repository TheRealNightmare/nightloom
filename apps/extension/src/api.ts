/** The few Nightloom API calls the extension makes, with a personal API token. */

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export interface CaseChoice {
  id: string;
  title: string;
  role: "owner" | "editor";
}

export interface Finding {
  type: string;
  value: string;
  key: string;
  written: string;
  context: string;
}

export interface Found {
  findings: Finding[];
  personSkipped: number;
}

export type Kept = { kept: true; id: string } | { kept: false; id: string | null };

type Fetch = (input: string, init?: RequestInit) => Promise<Response>;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function detailOf(body: unknown): string | null {
  if (!isRecord(body)) return null;
  const detail = body["detail"];
  if (typeof detail === "string") return detail;
  if (isRecord(detail) && typeof detail["message"] === "string") return detail["message"];
  if (Array.isArray(detail) && isRecord(detail[0]) && typeof detail[0]["msg"] === "string") {
    return detail[0]["msg"];
  }
  return null;
}

const MESSAGES: Record<number, string> = {
  401: "Nightloom did not accept the token. It may have expired or been deleted.",
  403: "Nightloom refused this.",
  404: "Nightloom could not find that case. You may no longer be a member.",
};

export class Nightloom {
  readonly server: string;
  readonly #token: string;
  readonly #fetch: Fetch;

  constructor(
    server: string,
    token: string,
    fetchImpl: Fetch = (input, init) => fetch(input, init),
  ) {
    this.server = server;
    this.#token = token;
    this.#fetch = fetchImpl;
  }

  caseUrl(caseId: string): string {
    return `${this.server}/cases/${encodeURIComponent(caseId)}/graph`;
  }

  async #call(
    path: string,
    init: { method?: string; json?: unknown; bytes?: Uint8Array } = {},
  ): Promise<{ status: number; body: unknown }> {
    const headers: Record<string, string> = {
      Accept: "application/json",
      Authorization: `Bearer ${this.#token}`,
    };
    let body: BodyInit | undefined;
    if (init.json !== undefined) {
      headers["Content-Type"] = "application/json";
      body = JSON.stringify(init.json);
    } else if (init.bytes !== undefined) {
      headers["Content-Type"] = "application/octet-stream";
      body = new Blob([init.bytes as BlobPart]);
    }
    let response: Response;
    try {
      response = await this.#fetch(`${this.server}/api/v1${path}`, {
        method: init.method ?? "GET",
        headers,
        ...(body === undefined ? {} : { body }),
        credentials: "omit",
      });
    } catch {
      throw new ApiError(0, `Could not reach ${this.server}.`);
    }
    let parsed: unknown = null;
    try {
      parsed = await response.json();
    } catch {
      parsed = null;
    }
    return { status: response.status, body: parsed };
  }

  #fail(status: number, body: unknown): never {
    throw new ApiError(
      status,
      detailOf(body) ?? MESSAGES[status] ?? `Nightloom answered with an error (${status}).`,
    );
  }

  /** Whose the token is. */
  async me(): Promise<{ displayName: string }> {
    const { status, body } = await this.#call("/api-tokens/current");
    if (status !== 200 || !isRecord(body) || typeof body["display_name"] !== "string") {
      this.#fail(status === 200 ? 502 : status, body);
    }
    return { displayName: body["display_name"] };
  }

  /** Open cases you can add to (you are an editor or owner). */
  async writableCases(): Promise<CaseChoice[]> {
    const { status, body } = await this.#call("/cases?limit=200&status=open");
    if (status !== 200 || !isRecord(body) || !Array.isArray(body["items"])) {
      this.#fail(status === 200 ? 502 : status, body);
    }
    return body["items"].flatMap((item: unknown) => {
      if (!isRecord(item)) return [];
      const { id, title, my_role: role } = item;
      return typeof id === "string" &&
        typeof title === "string" &&
        (role === "owner" || role === "editor")
        ? [{ id, title, role }]
        : [];
    });
  }

  /** Add an entity (or a new observation of one the case has). */
  async addEntity(
    caseId: string,
    type: string,
    value: string,
    note: string,
  ): Promise<{ created: boolean; key: string }> {
    const { status, body } = await this.#call(`/cases/${encodeURIComponent(caseId)}/entities`, {
      method: "POST",
      json: { type, value, note },
    });
    if ((status !== 200 && status !== 201) || !isRecord(body) || typeof body["key"] !== "string") {
      this.#fail(status, body);
    }
    return { created: status === 201, key: body["key"] };
  }

  /** Find entities in a text with Nightloom's rules (nothing is added yet). */
  async findEntities(caseId: string, text: string): Promise<Found> {
    const { status, body } = await this.#call(`/cases/${encodeURIComponent(caseId)}/extractions`, {
      method: "POST",
      json: { text, use_ai: false },
    });
    if (status !== 201 || !isRecord(body) || !Array.isArray(body["findings"])) {
      this.#fail(status, body);
    }
    const findings = body["findings"].flatMap((item: unknown) => {
      if (!isRecord(item)) return [];
      const { type, value, key, written, context } = item;
      return typeof type === "string" &&
        typeof value === "string" &&
        typeof key === "string" &&
        typeof written === "string" &&
        typeof context === "string"
        ? [{ type, value, key, written, context }]
        : [];
    });
    const skipped = body["person_skipped"];
    return { findings, personSkipped: typeof skipped === "number" ? skipped : 0 };
  }

  /** Keep a file as evidence; a file the case keeps already is not kept twice. */
  async keepFile(
    caseId: string,
    bytes: Uint8Array,
    filename: string,
    description: string,
  ): Promise<Kept> {
    const query = new URLSearchParams({ filename, description });
    const { status, body } = await this.#call(
      `/cases/${encodeURIComponent(caseId)}/evidence-items?${query.toString()}`,
      { method: "POST", bytes },
    );
    if (status === 201 && isRecord(body) && typeof body["id"] === "string") {
      return { kept: true, id: body["id"] };
    }
    if (status === 409) {
      const detail = isRecord(body) ? body["detail"] : null;
      const id = isRecord(detail) && typeof detail["id"] === "string" ? detail["id"] : null;
      return { kept: false, id };
    }
    this.#fail(status, body);
  }
}
