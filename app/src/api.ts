import type {EditResult, State} from "./types";

async function json<T>(response: Response): Promise<T> {
  const text = await response.text();
  let body: unknown = null;
  try {
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (!response.ok) {
    const candidate = body as {error?: {code?: string; message?: string}} | null;
    const detail = candidate?.error?.message ?? response.statusText;
    const code = candidate?.error?.code ?? String(response.status);
    throw new Error(`${code}: ${detail}`);
  }
  return body as T;
}

export async function fetchState(): Promise<State> {
  const response = await fetch("/api/state", {cache: "no-store"});
  return json<State>(response);
}

export async function post<T>(path: string, body: unknown): Promise<T> {
  const response = await fetch(path, {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(body ?? {}),
  });
  return json<T>(response);
}

export function edit(op: string, args: Record<string, unknown>): Promise<EditResult> {
  return post<EditResult>("/api/edit", {op, args});
}

export function undo(): Promise<EditResult> {
  return post<EditResult>("/api/undo", {});
}

export function cut(payload: {
  what: "silences" | "fillers";
  track: string;
  clip_id?: string | null;
  min_gap?: number;
  pad?: number;
}): Promise<EditResult> {
  return post<EditResult>("/api/cut", payload);
}
