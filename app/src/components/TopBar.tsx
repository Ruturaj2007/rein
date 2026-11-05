import type {State} from "../types";
import {timecode} from "../format";

const LABELS: Record<string, string> = {
  ready: "Ready",
  rendering: "Rendering",
  error: "Render failed",
  invalid: "Needs attention",
  idle: "Idle",
  offline: "Offline",
};

export default function TopBar({
  state,
  connected,
  busy,
  onUndo,
  onProjects,
}: {
  state: State;
  connected: boolean;
  busy: boolean;
  onUndo: () => void;
  onProjects?: () => void;
}) {
  const timeline = state.timeline;
  const status = connected ? state.preview.status : "offline";
  const label = LABELS[status] ?? status;
  const title = state.preview.error ?? undefined;

  return (
    <header className="topbar" data-tauri-drag-region>
      <div className="brand">
        <span className="mark" />
        <b>rein</b>
        <span className="project">{state.project.name ?? "untitled"}</span>
        {timeline ? (
          <span className="meta">
            {timecode(timeline.duration)} · {timeline.fps} fps · {timeline.width}×{timeline.height}
          </span>
        ) : null}
      </div>
      <div className="topbar-right">
        <span className={`badge ${status}`} title={title}>
          <i className="dot" />
          {label}
        </span>
        <button
          className="btn"
          onClick={onUndo}
          disabled={!state.can_undo || busy || !connected}
          title="Undo the newest live edit (⌘Z)"
        >
          Undo
        </button>
        {onProjects ? (
          <button className="btn" onClick={onProjects} disabled={busy} title="Back to the start screen">
            Projects
          </button>
        ) : null}
        <a className="link" href="/">
          Classic
        </a>
      </div>
    </header>
  );
}
