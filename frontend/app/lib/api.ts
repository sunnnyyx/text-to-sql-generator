import type { QueryResult, Table } from "../types";

const apiUrl = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");

function readDetail(body: unknown): string | null {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;
    if (typeof detail === "string" && detail.trim()) return detail;
    if (Array.isArray(detail)) {
      const messages = detail.flatMap((item) => {
        if (!item || typeof item !== "object") return [];
        const { loc, msg } = item as { loc?: unknown; msg?: unknown };
        if (typeof msg !== "string" || !msg.trim()) return [];
        const field = Array.isArray(loc) && typeof loc[loc.length - 1] === "string" ? loc[loc.length - 1] : null;
        return [field ? `${field}: ${msg}` : msg];
      });
      if (messages.length > 0) return messages.join("; ");
    }
  }
  return null;
}

export async function request<T>(path: string, token: string, connection?: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers);
  if (options.body) headers.set("Content-Type", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (connection) headers.set("X-Database-Connection", connection);
  const response = await fetch(`${apiUrl}${path}`, {
    ...options,
    headers,
    cache: "no-store",
    signal: options.signal || AbortSignal.timeout(240_000),
  });
  if (response.status === 204) return undefined as T;
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(readDetail(data) ?? `The request failed (HTTP ${response.status}).`);
  }
  if (data === null) throw new Error("The API returned an unreadable response.");
  return data as T;
}

export function getErrorMessage(error: unknown): string {
  if (error instanceof Error) {
    if (error.name === "TimeoutError") return "The request timed out. Try again.";
    if (error instanceof TypeError) return "Could not reach the Text-to-SQL API. Check that the backend is running.";
    return error.message;
  }
  return "Something went wrong. Try again.";
}

function isQueryResult(value: unknown): value is QueryResult {
  if (!value || typeof value !== "object") return false;
  const v = value as Record<string, unknown>;
  return (
    typeof v.sql === "string" &&
    typeof v.explanation === "string" &&
    Array.isArray(v.columns) &&
    v.columns.every((c) => typeof c === "string") &&
    typeof v.row_count === "number" &&
    typeof v.truncated === "boolean" &&
    Array.isArray(v.rows) &&
    v.rows.every((r) => Array.isArray(r))
  );
}

export async function getSchema(token: string, connection?: string, signal?: AbortSignal): Promise<Table[]> {
  const schema = await request<unknown>("/schema", token, connection, { signal });
  if (!Array.isArray(schema)) throw new Error("Unexpected response from the schema endpoint.");
  return schema;
}

export async function generateSql(question: string, clarification: string | undefined, token: string, connection?: string) {
  const reply = await request<unknown>("/generate-sql", token, connection, {
    method: "POST",
    body: JSON.stringify({ question, clarification }),
  });
  if (isQueryResult(reply)) return reply;
  if (reply && typeof reply === "object" && "clarification" in reply && typeof reply.clarification === "string") {
    return { clarification: reply.clarification };
  }
  throw new Error("The server returned an unexpected response.");
}
