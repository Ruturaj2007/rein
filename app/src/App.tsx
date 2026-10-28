import {useCallback, useEffect, useRef, useState} from "react";
import {cut, edit, fetchState, undo} from "./api";
import type {Selection, State} from "./types";
import TopBar from "./components/TopBar";
import Stage from "./components/Stage";
import Timeline from "./components/Timeline";
import Inspector from "./components/Inspector";
import Activity from "./components/Activity";

type Toast = {message: string; tone: "error" | "info"};

export default function App() {
  const [state, setState] = useState<State | null>(null);
  const [connectionError, setConnectionError] = useState<string | null>(null);
  const [selection, setSelection] = useState<Selection>(null);
  const [playhead, setPlayhead] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<Toast | null>(null);
  const videoRef = useRef<HTMLVideoElement>(null);
  const toastTimer = useRef<number | undefined>(undefined);

  const flash = useCallback((message: string, tone: Toast["tone"] = "error") => {
    setToast({message, tone});
    window.clearTimeout(toastTimer.current);
    toastTimer.current = window.setTimeout(() => setToast(null), 6000);
  }, []);

  const refresh = useCallback(async () => {
    try {
      const next = await fetchState();
      setState(next);
      setConnectionError(null);
    } catch (error) {
      setConnectionError(error instanceof Error ? error.message : String(error));
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = window.setInterval(() => void refresh(), 1500);
    return () => {
      window.clearInterval(timer);
      window.clearTimeout(toastTimer.current);
    };
  }, [refresh]);

  useEffect(() => {
    const duration = state?.timeline?.duration ?? 0;
    if (playhead > duration) setPlayhead(duration);
  }, [state, playhead]);

  // A selection survives polling only while its clip exists.
  useEffect(() => {
    if (!state || !selection) return;
    const track = state.timeline?.tracks.find((item) => item.id === selection.track);
    if (!track || !track.clips.some((clip) => clip.id === selection.clipId)) {
      setSelection(null);
    }
  }, [state, selection]);

  const apply = useCallback(
    async (op: string, args: Record<string, unknown>): Promise<boolean> => {
      setBusy(true);
      try {
        const result = await edit(op, args);
        if (!result.ok) {
          flash(`${result.error?.code ?? "REFUSED"}: ${result.error?.message ?? "edit refused"}`);
          return false;
        }
        await refresh();
        return true;
      } catch (error) {
        flash(error instanceof Error ? error.message : String(error));
        return false;
      } finally {
        setBusy(false);
      }
    },
    [flash, refresh],
  );

  const runUndo = useCallback(async () => {
    setBusy(true);
    try {
      const result = await undo();
      if (!result.ok) {
        flash(`${result.error?.code ?? "REFUSED"}: ${result.error?.message ?? "nothing to undo"}`);
      }
      await refresh();
    } catch (error) {
      flash(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  }, [flash, refresh]);

  const runCut = useCallback(
    async (what: "silences" | "fillers") => {
      const timeline = state?.timeline;
      if (!timeline) return;
      const selected = selection
        ? timeline.tracks
            .find((track) => track.id === selection.track)
            ?.clips.find((clip) => clip.id === selection.clipId)
        : undefined;
      const selectedTrack = selection
        ? timeline.tracks.find((track) => track.id === selection.track)
        : undefined;
      const targetTrack =
        selected && selectedTrack?.kind === "video"
          ? selectedTrack
          : timeline.tracks.find((track) => track.kind === "video");
      if (!targetTrack) {
        flash("there is no picture track to tighten", "info");
        return;
      }
      setBusy(true);
      try {
        const result = await cut({
          what,
          track: targetTrack.id,
          clip_id: selected && selectedTrack?.kind === "video" ? selected.id : null,
        });
        if (!result.ok) {
          flash(`${result.error?.code ?? "REFUSED"}: ${result.error?.message ?? "nothing to cut"}`);
        }
        await refresh();
      } catch (error) {
        flash(error instanceof Error ? error.message : String(error));
      } finally {
        setBusy(false);
      }
    },
    [flash, refresh, selection, state],
  );

  const seek = useCallback(
    (seconds: number) => {
      const duration = state?.timeline?.duration ?? 0;
      const clamped = Math.max(0, Math.min(duration, seconds));
      setPlayhead(clamped);
      const video = videoRef.current;
      if (video) {
        try {
          video.currentTime = clamped;
        } catch {
          // the proxy may not have metadata yet
        }
      }
    },
    [state],
  );

  const togglePlay = useCallback(() => {
    const video = videoRef.current;
    if (!video) return;
    if (video.paused) {
      void video.play().catch(() => undefined);
    } else {
      video.pause();
    }
  }, []);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (
        target &&
        (["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) || target.isContentEditable)
      ) {
        return;
      }
      if (event.code === "Space") {
        event.preventDefault();
        togglePlay();
        return;
      }
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "z") {
        event.preventDefault();
        if (!busy && state?.can_undo) void runUndo();
        return;
      }
      if (event.key === "Escape") {
        setSelection(null);
        return;
      }
      if ((event.key === "Backspace" || event.key === "Delete") && selection && !busy) {
        event.preventDefault();
        void apply("remove_clip", {
          track: selection.track,
          clip_id: selection.clipId,
        }).then(() => setSelection(null));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [apply, busy, runUndo, selection, state?.can_undo, togglePlay]);

  if (!state) {
    return (
      <div className="loading">
        <div className="brand">
          <span className="mark" />
          <b>rein</b>
        </div>
        {connectionError ? (
          <>
            <p className="error">{connectionError}</p>
            <p className="message">
              Start the preview server with <code>rein preview project.json</code>, then reload.
            </p>
            <button className="btn" onClick={() => void refresh()}>
              Retry
            </button>
          </>
        ) : (
          <span className="message">Connecting to the editing surface…</span>
        )}
      </div>
    );
  }

  const timeline = state.timeline;

  return (
    <div className="app">
      <TopBar
        state={state}
        connected={!connectionError}
        busy={busy}
        onUndo={() => void runUndo()}
      />
      <main className="workspace">
        <div className="left">
          <Stage
            state={state}
            videoRef={videoRef}
            playing={playing}
            playhead={playhead}
            onPlayingChange={setPlaying}
            onPlayhead={setPlayhead}
            onSeek={seek}
            onTogglePlay={togglePlay}
          />
          {timeline ? (
            <Timeline
              state={state}
              selection={selection}
              playhead={playhead}
              busy={busy}
              onSelect={setSelection}
              onSeek={seek}
              onApply={apply}
              onCut={(what) => void runCut(what)}
            />
          ) : null}
        </div>
        <aside className="rail">
          <Inspector
            state={state}
            selection={selection}
            busy={busy}
            onSelect={setSelection}
            onApply={apply}
            onSeek={seek}
            onFlash={flash}
          />
          <Activity
            state={state}
            playhead={playhead}
            onRefresh={refresh}
            onFlash={flash}
            onSeek={seek}
          />
        </aside>
      </main>
      {toast ? <div className={`toast ${toast.tone === "info" ? "info" : ""}`}>{toast.message}</div> : null}
    </div>
  );
}
