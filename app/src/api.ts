import type {
  ApiError,
  AppState,
  EditResult,
  ImportResult,
  State,
} from "./types";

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

export async function fetchState(): Promise<AppState> {
  const response = await fetch("/api/state", {cache: "no-store"});
  return json<AppState>(response);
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

// -- the front door ------------------------------------------------------

export type Opened = {
  ok: boolean;
  project: string | null;
  created?: string;
  recents?: State["workspace"]["recents"];
  error?: ApiError;
};

export function createProject(payload: {
  name: string;
  directory: string;
  fps?: number;
  width?: number;
  height?: number;
}): Promise<Opened> {
  return post<Opened>("/api/project/new", payload);
}

export function openProject(path: string): Promise<Opened> {
  return post<Opened>("/api/project/open", {path});
}

export function closeProject(): Promise<Opened> {
  return post<Opened>("/api/project/close", {});
}

export function firstCut(payload: {gain_db?: number} = {}): Promise<EditResult & {clips?: number}> {
  return post<EditResult & {clips?: number}>("/api/first-cut", payload);
}

export function startIndex(payload: {force?: boolean} = {}): Promise<{ok: boolean; error?: ApiError}> {
  return post<{ok: boolean; error?: ApiError}>("/api/index", payload);
}

/**
 * Upload files the way a browser can: the body *is* the files, with progress.
 * `fetch` cannot report upload progress, so this one request uses XHR.
 */
export function uploadFiles(
  files: File[],
  onProgress?: (fraction: number) => void,
): Promise<ImportResult> {
  return new Promise((resolve, reject) => {
    const body = new FormData();
    for (const file of files) {
      body.append("files", file, file.name);
    }
    const request = new XMLHttpRequest();
    request.open("POST", "/api/import");
    request.upload.onprogress = (event) => {
      if (onProgress && event.lengthComputable && event.total > 0) {
        onProgress(event.loaded / event.total);
      }
    };
    request.onload = () => {
      let parsed: ImportResult | null = null;
      try {
        parsed = JSON.parse(request.responseText) as ImportResult;
      } catch {
        parsed = null;
      }
      if (request.status >= 200 && request.status < 300 && parsed) {
        resolve(parsed);
        return;
      }
      const error = parsed?.error;
      reject(
        new Error(
          error
            ? `${error.code}: ${error.message}${error.hint ? ` — ${error.hint}` : ""}`
            : `the upload failed (HTTP ${request.status})`,
        ),
      );
    };
    request.onerror = () => reject(new Error("the upload could not reach the server"));
    request.send(body);
  });
}
