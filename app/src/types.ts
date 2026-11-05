export type ClipKind = "video" | "audio" | "graphic";

export type Clip = {
  id: string;
  kind: ClipKind;
  media: string;
  start: number;
  end: number;
  source_in: number;
  source_out: number;
  speed: number;
  fade_in: number;
  fade_out: number;
  anchor_in: string | null;
  anchor_out: string | null;
  gain_db?: number;
  duck_db?: number;
  duck_pad?: number;
  transition_in?: number;
  transition_kind?: "dissolve" | "wipe";
  x?: number;
  y?: number;
  scale?: number;
  opacity?: number;
  composition?: string;
  props?: Record<string, string>;
  duration?: number;
};

export type Track = {
  id: string;
  kind: ClipKind;
  clips: Clip[];
};

export type Timeline = {
  name: string;
  fps: number;
  width: number;
  height: number;
  duration: number;
  tracks: Track[];
  markers: Record<string, number>;
  media: {id: string; path: string; kind: string}[];
};

export type Issue = {
  code: string;
  path?: string;
  message: string;
  hint?: string;
};

export type PreviewStatus = "idle" | "rendering" | "ready" | "error" | "invalid";

export type OpRecord = {
  seq: number;
  ts: string | null;
  author: "human" | "agent" | string;
  op: string;
  args: Record<string, unknown>;
  note?: string | null;
  undoes?: number | null;
  rolled_back: boolean;
};

export type Comment = {
  id: string;
  at: number;
  text: string;
  author: string;
  created: string;
  resolved: boolean;
};

export type AgentEvent = {
  step?: number;
  tool?: string;
  args?: Record<string, unknown>;
  ok: boolean;
  error?: {code?: string; message?: string} | null;
};

export type AgentState = {
  status: "idle" | "running" | "waiting" | "done" | "error" | "stopped";
  prompt: string;
  model: string | null;
  events: AgentEvent[];
  pending: {op: string; args: Record<string, unknown>} | null;
  summary: string | null;
  error: {code: string; message: string; hint?: string} | null;
  started: number | null;
  finished: number | null;
  auto: boolean;
};

export type CompositionSpec = {
  id: string;
  label: string;
  description: string;
  props: Record<
    string,
    {
      type: "string" | "color" | "enum";
      required?: boolean;
      default?: string;
      min_length?: number;
      max_length?: number;
      values?: string[];
    }
  >;
};

export type ProjectInfo = {
  path: string;
  name?: string;
  fps?: number;
  width?: number;
  height?: number;
  duration?: number;
};

export type RecentProject = {
  path: string;
  name: string;
  opened: string | null;
  exists: boolean;
  fps?: number;
  clips?: number;
};

export type JobState = {
  name: string | null;
  running: boolean;
  done: boolean;
  error: string | null;
  lines: string[];
  started: string | null;
  finished: string | null;
  result: Record<string, unknown> | null;
};

export type Workspace = {
  open: boolean;
  recents: RecentProject[];
  default_dir: string;
  job: JobState;
  error: {code: string; message: string; hint?: string} | null;
};

export type ApiError = {code: string; message: string; hint?: string};

export type ImportedFile = {
  id: string;
  kind: string;
  path: string;
  seq: number;
  steps: string[];
  clip_id: string | null;
  track: string | null;
};

export type ImportResult = {
  ok: boolean;
  added: ImportedFile[];
  refused: {file: string; error: ApiError}[];
  skipped: string[];
  error?: ApiError;
};

export type State = {
  ok: boolean;
  project: ProjectInfo;
  workspace: Workspace;
  timeline: Timeline | null;
  compositions: CompositionSpec[];
  beats: Record<string, {bpm: number; strength: number; times: number[]}>;
  speech: [number, number][];
  issues: {errors: Issue[]; warnings: Issue[]};
  preview: {
    status: PreviewStatus;
    url: string | null;
    poster: string | null;
    stale: boolean;
    error: string | null;
  };
  ops: OpRecord[];
  can_undo: boolean;
  comments: Comment[];
  agent: AgentState;
};

/** The server with nothing open: the app shows the start screen. */
export type EmptyState = {
  ok: false;
  project: null;
  workspace: Workspace;
};

export type AppState = State | EmptyState;

export type EditResult = {
  ok: boolean;
  error?: {code: string; message: string; hint?: string};
  timeline?: Timeline;
  warnings?: Issue[];
};

export type Selection = {track: string; clipId: string} | null;
