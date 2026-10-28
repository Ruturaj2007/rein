import {useEffect, useRef, type RefObject} from "react";
import type {State} from "../types";
import {timecode} from "../format";

export default function Stage({
  state,
  videoRef,
  playing,
  playhead,
  onPlayingChange,
  onPlayhead,
  onSeek,
  onTogglePlay,
}: {
  state: State;
  videoRef: RefObject<HTMLVideoElement | null>;
  playing: boolean;
  playhead: number;
  onPlayingChange: (playing: boolean) => void;
  onPlayhead: (seconds: number) => void;
  onSeek: (seconds: number) => void;
  onTogglePlay: () => void;
}) {
  const timeline = state.timeline;
  const duration = timeline?.duration ?? 0;
  const url = state.preview.url;
  const lastTime = useRef(playhead);

  useEffect(() => {
    lastTime.current = playhead;
  }, [playhead]);

  // The proxy URL carries a token; when a new cut lands, keep the playhead
  // where the viewer left it rather than snapping back to zero.
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    const target = Math.min(lastTime.current, duration || 0);
    const restore = () => {
      try {
        video.currentTime = target;
      } catch {
        // metadata not ready; the next load will try again
      }
    };
    if (video.readyState >= 1) restore();
    else video.addEventListener("loadedmetadata", restore, {once: true});
    return () => video.removeEventListener("loadedmetadata", restore);
  }, [url, duration, videoRef]);

  const errors = state.issues.errors;
  const warnings = state.issues.warnings;
  const hasVideo = Boolean(url) && Boolean(timeline) && errors.length === 0;
  const progress = duration > 0 ? Math.min(100, (playhead / duration) * 100) : 0;

  return (
    <section className="stage-panel">
      <div className="stage">
        {hasVideo && url ? (
          <video
            ref={videoRef}
            src={url}
            poster={state.preview.poster ?? undefined}
            preload="auto"
            playsInline
            onClick={onTogglePlay}
            onPlay={() => onPlayingChange(true)}
            onPause={() => onPlayingChange(false)}
            onTimeUpdate={(event) => onPlayhead(event.currentTarget.currentTime)}
            onEnded={() => onPlayingChange(false)}
          />
        ) : (
          <div className="placeholder">
            <span className="kicker">
              {errors.length ? "Project needs attention" : "Preview"}
            </span>
            <span className="headline">
              {errors.length
                ? "The timeline cannot be resolved yet."
                : state.preview.status === "rendering"
                  ? "Building the proxy render…"
                  : "No preview has been rendered yet."}
            </span>
            <span className="detail">
              {errors.length
                ? "Fix the issues below; the preview returns as soon as the project validates."
                : state.preview.status === "rendering"
                  ? "The cut is rendered in the background at 360p. This page will switch over when it is ready."
                  : "The server renders a 360p proxy whenever project.json changes."}
            </span>
            {errors.length ? (
              <div className="issue-stack">
                {errors.slice(0, 4).map((issue) => (
                  <div className="issue" key={`${issue.code}-${issue.path}`}>
                    <span className="code">{issue.code}</span>
                    {issue.message}
                    {issue.hint ? <div className="hint">{issue.hint}</div> : null}
                  </div>
                ))}
              </div>
            ) : null}
            {!errors.length && warnings.length ? (
              <div className="issue-stack">
                {warnings.slice(0, 3).map((issue) => (
                  <div className="issue warn" key={`${issue.code}-${issue.path}`}>
                    <span className="code">{issue.code}</span>
                    {issue.message}
                    {issue.hint ? <div className="hint">{issue.hint}</div> : null}
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        )}
        <span
          className={`stage-strip ${
            state.preview.status === "ready" && !state.preview.stale
              ? "ready"
              : state.preview.status === "error"
                ? "error"
                : ""
          }`}
        >
          <i className="dot" />
          {state.preview.status === "rendering"
            ? "Rendering"
            : state.preview.stale
              ? "Previous cut"
              : state.preview.status === "error"
                ? "Render failed"
                : "Proxy · 360p"}
        </span>
      </div>
      <div className="transport">
        <button
          className={`play ${playing ? "playing" : ""}`}
          onClick={onTogglePlay}
          disabled={!hasVideo}
          title={playing ? "Pause (space)" : "Play (space)"}
          aria-label={playing ? "Pause" : "Play"}
        >
          {playing ? (
            <svg width="9" height="10" viewBox="0 0 9 10" fill="currentColor">
              <rect x="0.5" y="0.5" width="2.6" height="9" rx="0.7" />
              <rect x="5.9" y="0.5" width="2.6" height="9" rx="0.7" />
            </svg>
          ) : (
            <svg width="9" height="10" viewBox="0 0 9 10" fill="currentColor">
              <path d="M1.2 0.9c0-.7.75-1.1 1.34-.76l6.1 3.6c.58.34.58 1.18 0 1.52l-6.1 3.6c-.59.35-1.34-.05-1.34-.76V0.9z" />
            </svg>
          )}
        </button>
        <span className="time">
          <b>{timecode(playhead)}</b> <span>/ {timecode(duration)}</span>
        </span>
        <input
          className="scrub"
          type="range"
          min={0}
          max={Math.max(duration, 0.001)}
          step={0.01}
          value={Math.min(playhead, duration || 0)}
          style={{"--progress": `${progress}%`} as React.CSSProperties}
          onChange={(event) => onSeek(Number(event.target.value))}
          disabled={!duration}
          aria-label="Playhead"
        />
        <span className="quality">proxy</span>
      </div>
    </section>
  );
}
