import {useEffect, useRef, useState} from "react";
import type {Clip, Selection, State, Track} from "../types";
import {clockRuler, short, tickStep, timeValue} from "../format";

type DragMode = "move" | "in" | "out";

type DragState = {
  trackId: string;
  clipId: string;
  mode: DragMode;
  startX: number;
  width: number;
  base: Clip;
  delta: number;
};

function laneHeight(kind: Track["kind"]): number {
  if (kind === "audio") return 25;
  if (kind === "graphic") return 27;
  return 33;
}

export default function Timeline({
  state,
  selection,
  playhead,
  busy,
  onSelect,
  onSeek,
  onApply,
  onCut,
}: {
  state: State;
  selection: Selection;
  playhead: number;
  busy: boolean;
  onSelect: (selection: Selection) => void;
  onSeek: (seconds: number) => void;
  onApply: (op: string, args: Record<string, unknown>) => Promise<boolean>;
  onCut: (what: "silences" | "fillers") => void;
}) {
  const timeline = state.timeline;
  const duration = Math.max(timeline?.duration ?? 0, 0.001);
  const tracks = timeline?.tracks ?? [];
  const bedId = tracks.find((track) => track.kind === "video")?.id;
  const stageRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(600);
  const [drag, setDrag] = useState<DragState | null>(null);
  const [seeking, setSeeking] = useState(false);

  useEffect(() => {
    const element = stageRef.current;
    if (!element) return;
    const observer = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (entry) setWidth(entry.contentRect.width);
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const seekFromX = (clientX: number) => {
    const element = stageRef.current;
    if (!element) return;
    const rect = element.getBoundingClientRect();
    if (rect.width <= 0) return;
    onSeek(((clientX - rect.left) / rect.width) * duration);
  };

  const beginDrag = (
    event: React.PointerEvent,
    track: Track,
    clip: Clip,
    mode: DragMode,
  ) => {
    if (event.button !== 0 || busy) return;
    event.stopPropagation();
    onSelect({track: track.id, clipId: clip.id});
    if (mode !== "move" && clip.kind === "graphic") return;
    const measured = stageRef.current?.clientWidth ?? 0;
    if (!measured) return;
    (event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
    setDrag({
      trackId: track.id,
      clipId: clip.id,
      mode,
      startX: event.clientX,
      width: measured,
      base: clip,
      delta: 0,
    });
  };

  const moveDrag = (event: React.PointerEvent) => {
    if (!drag) return;
    event.stopPropagation();
    const delta = ((event.clientX - drag.startX) / drag.width) * duration;
    setDrag({...drag, delta});
  };

  const endDrag = (event: React.PointerEvent) => {
    if (!drag) return;
    event.stopPropagation();
    const {base, trackId, mode} = drag;
    let delta = drag.delta;
    if (mode === "in") delta = Math.max(delta, -base.start);
    if (mode === "out") delta = Math.max(delta, 0.05 - (base.end - base.start));
    setDrag(null);
    if (Math.abs(delta) < 0.002) return;
    const round = (value: number) => Math.round(value * 1000) / 1000;

    if (mode === "move") {
      const nextStart = Math.max(0, round(base.start + delta));
      if (Math.abs(nextStart - base.start) > 0.001) {
        void onApply("move_clip", {
          track: trackId,
          clip_id: base.id,
          timeline_start: timeValue(nextStart),
        });
      }
      return;
    }
    if (mode === "in") {
      const nextIn = Math.max(0, round(base.source_in + delta * base.speed));
      const nextStart = Math.max(0, round(base.start + delta));
      if (nextIn < base.source_out - 0.001) {
        void onApply("trim_head", {
          track: trackId,
          clip_id: base.id,
          source_in: timeValue(nextIn),
          timeline_start: timeValue(nextStart),
        });
      }
      return;
    }
    const nextOut = round(base.source_out + delta * base.speed);
    if (nextOut > base.source_in + 0.001) {
      void onApply("trim_clip", {
        track: trackId,
        clip_id: base.id,
        source_in: timeValue(base.source_in),
        source_out: timeValue(nextOut),
      });
    }
  };

  const visual = (clip: Clip) => {
    const span = clip.end - clip.start;
    if (!drag || drag.clipId !== clip.id) return {left: clip.start, width: span};
    let delta = drag.delta;
    if (drag.mode === "in") delta = Math.max(delta, -clip.start);
    if (drag.mode === "out") delta = Math.max(delta, 0.05 - span);
    if (drag.mode === "move") {
      return {left: Math.max(0, clip.start + delta), width: span};
    }
    if (drag.mode === "in") return {left: clip.start + delta, width: span - delta};
    return {left: clip.start, width: span + delta};
  };

  const clipLabel = (clip: Clip) => {
    if (clip.kind === "graphic") {
      return (
        clip.props?.text ??
        clip.props?.name ??
        state.compositions.find((item) => item.id === clip.composition)?.label ??
        "graphic"
      );
    }
    return clip.media;
  };

  const step = tickStep(duration, width);
  const ticks: number[] = [];
  for (let index = 0; index * step <= duration + 0.0001; index += 1) {
    ticks.push(index * step);
  }
  const clipCount = tracks.reduce((total, track) => total + track.clips.length, 0);

  return (
    <section className="timeline">
      <div className="tl-head">
        <div className="tl-title">
          Timeline
          <span className="tl-sub">
            {clipCount} {clipCount === 1 ? "clip" : "clips"} · {tracks.length}{" "}
            {tracks.length === 1 ? "track" : "tracks"}
          </span>
        </div>
        <div className="tl-actions">
          <button
            className="btn tiny"
            onClick={() => onCut("silences")}
            disabled={busy || !tracks.some((track) => track.kind === "video")}
            title={
              selection
                ? "Cut pauses from the selected clip"
                : "Cut pauses from the whole picture track"
            }
          >
            Cut pauses
          </button>
          <button
            className="btn tiny"
            onClick={() => onCut("fillers")}
            disabled={busy || !tracks.some((track) => track.kind === "video")}
            title={
              selection
                ? "Cut filler words from the selected clip"
                : "Cut filler words from the whole picture track"
            }
          >
            Cut fillers
          </button>
        </div>
      </div>
      <div className="tl-body">
        <div className="tl-labels">
          <div className="tl-ruler-spacer" />
          {tracks.map((track) => (
            <div
              className="tl-label"
              key={track.id}
              style={{height: laneHeight(track.kind)}}
              title={track.id}
            >
              {track.id === "graphics" ? "gfx" : track.id}
            </div>
          ))}
        </div>
        <div className="tl-stage" ref={stageRef}>
          <div
            className="ruler"
            onPointerDown={(event) => {
              event.currentTarget.setPointerCapture(event.pointerId);
              setSeeking(true);
              seekFromX(event.clientX);
            }}
            onPointerMove={(event) => {
              if (seeking) seekFromX(event.clientX);
            }}
            onPointerUp={() => setSeeking(false)}
            onPointerCancel={() => setSeeking(false)}
          >
            {ticks.map((tick, index) => (
              <span
                className={`tick ${index === 0 ? "first" : ""}`}
                key={tick}
                style={{left: `${(tick / duration) * 100}%`}}
              >
                {clockRuler(tick)}
              </span>
            ))}
            {timeline
              ? Object.entries(timeline.markers).map(([name, at]) => (
                  <span
                    className="marker"
                    key={name}
                    style={{left: `${(at / duration) * 100}%`}}
                    title={`${name} · ${clockRuler(at)}`}
                  />
                ))
              : null}
          </div>
          {tracks.map((track) => (
            <div
              className="lane"
              key={track.id}
              style={{height: laneHeight(track.kind)}}
              onPointerDown={(event) => {
                if (event.target === event.currentTarget) seekFromX(event.clientX);
              }}
            >
              {track.clips.map((clip, index) => {
                const next = track.clips[index + 1];
                const box = visual(clip);
                const span = Math.max(clip.end - clip.start, 0.001);
                const left = (box.left / duration) * 100;
                const clipWidth = Math.max((box.width / duration) * 100, 0.12);
                const overlay = track.kind === "video" && track.id !== bedId;
                const kindClass =
                  clip.kind === "audio"
                    ? "audio"
                    : clip.kind === "graphic"
                      ? "graphic"
                      : overlay
                        ? "overlay"
                        : "";
                const selected =
                  selection?.track === track.id && selection.clipId === clip.id;
                const fadeIn = Math.min(clip.fade_in / span, 0.5);
                const fadeOut = Math.min(clip.fade_out / span, 0.5);
                const incoming = Math.min((clip.transition_in ?? 0) / 2 / span, 0.5);
                const outgoing = next
                  ? Math.min((next.transition_in ?? 0) / 2 / span, 0.5)
                  : 0;
                const beats = state.beats[clip.media]?.times ?? [];
                const beatTicks = beats
                  .filter(
                    (beat) => beat >= clip.source_in && beat <= clip.source_out,
                  )
                  .slice(0, 240)
                  .map((beat) => ((beat - clip.source_in) / clip.speed / span) * 100);
                const duckWindows: {left: number; width: number}[] = [];
                if (clip.kind === "audio" && (clip.duck_db ?? 0) < 0) {
                  const pad = clip.duck_pad ?? 0;
                  for (const window of state.speech) {
                    const from = Math.max(window[0] - pad, clip.start);
                    const to = Math.min(window[1] + pad, clip.end);
                    if (to > from) {
                      duckWindows.push({
                        left: ((from - clip.start) / span) * 100,
                        width: ((to - from) / span) * 100,
                      });
                    }
                  }
                }
                return (
                  <div
                    className={`clip ${kindClass} ${selected ? "sel" : ""} ${
                      drag?.clipId === clip.id ? "dragging" : ""
                    }`}
                    key={clip.id}
                    style={{left: `${left}%`, width: `${clipWidth}%`}}
                    title={`${clip.id} · ${clipLabel(clip)} · ${short(span)}`}
                    onPointerDown={(event) => beginDrag(event, track, clip, "move")}
                    onPointerMove={moveDrag}
                    onPointerUp={endDrag}
                    onPointerCancel={() => setDrag(null)}
                    onDoubleClick={() => onSeek(clip.start)}
                  >
                    {clip.kind !== "graphic" ? (
                      <>
                        <span
                          className="edge l"
                          onPointerDown={(event) => beginDrag(event, track, clip, "in")}
                        />
                        <span
                          className="edge r"
                          onPointerDown={(event) => beginDrag(event, track, clip, "out")}
                        />
                      </>
                    ) : null}
                    {beatTicks.map((tick, beatIndex) => (
                      <span
                        className="beat"
                        key={`${clip.id}-beat-${beatIndex}`}
                        style={{left: `${tick}%`}}
                      />
                    ))}
                    {duckWindows.map((window, duckIndex) => (
                      <span
                        className="duck"
                        key={`${clip.id}-duck-${duckIndex}`}
                        style={{left: `${window.left}%`, width: `${window.width}%`}}
                      />
                    ))}
                    {fadeIn > 0 ? (
                      <span className="fade in" style={{left: 0, width: `${fadeIn * 100}%`}} />
                    ) : null}
                    {fadeOut > 0 ? (
                      <span className="fade out" style={{right: 0, width: `${fadeOut * 100}%`}} />
                    ) : null}
                    {incoming > 0 ? (
                      <span className="hatch" style={{left: 0, width: `${incoming * 100}%`}} />
                    ) : null}
                    {outgoing > 0 ? (
                      <span className="hatch" style={{right: 0, width: `${outgoing * 100}%`}} />
                    ) : null}
                    <span className="name">{clipLabel(clip)}</span>
                    <span className="len">{short(span)}</span>
                  </div>
                );
              })}
            </div>
          ))}
          {tracks.length === 0 ? (
            <div className="tl-empty">No tracks in this project.</div>
          ) : null}
          <div
            className="playhead"
            style={{left: `${(playhead / duration) * 100}%`}}
          />
        </div>
      </div>
    </section>
  );
}
