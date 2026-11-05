import {useRef, useState} from "react";
import {firstCut, startIndex, uploadFiles} from "../api";
import type {ImportResult, State} from "../types";

function size(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
  if (bytes >= 1024 ** 2) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

export default function ImportPanel({
  state,
  onOpenEditor,
  onFlash,
  busy,
  setBusy,
}: {
  state: State;
  onOpenEditor: () => void;
  onFlash: (message: string, tone?: "error" | "info") => void;
  busy: boolean;
  setBusy: (busy: boolean) => void;
}) {
  const [dropped, setDropped] = useState<File[]>([]);
  const [over, setOver] = useState(false);
  const [uploading, setUploading] = useState<number | null>(null);
  const [result, setResult] = useState<ImportResult | null>(null);
  const picker = useRef<HTMLInputElement>(null);

  const clips = state.timeline?.tracks.reduce((total, track) => total + track.clips.length, 0) ?? 0;
  const job = state.workspace.job;
  const media = state.timeline?.media ?? [];

  const add = (files: FileList | null) => {
    if (!files?.length) return;
    setDropped((current) => [...current, ...Array.from(files)]);
  };

  const send = async () => {
    if (!dropped.length) return;
    setBusy(true);
    setUploading(0);
    try {
      const imported = await uploadFiles(dropped, (fraction) => setUploading(fraction));
      setResult(imported);
      setDropped([]);
      const skipped = imported.skipped.length ? `, skipped ${imported.skipped.length}` : "";
      onFlash(
        `imported ${imported.added.length} file${imported.added.length === 1 ? "" : "s"}${skipped}`,
        "info",
      );
    } catch (error) {
      onFlash(error instanceof Error ? error.message : String(error));
    } finally {
      setUploading(null);
      setBusy(false);
    }
  };

  const index = async () => {
    setBusy(true);
    try {
      await startIndex({});
      onFlash("indexing — the transcript and beats appear as they land", "info");
    } catch (error) {
      onFlash(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  const relay = async () => {
    setBusy(true);
    try {
      const cut = await firstCut({});
      onFlash(`laid ${cut.clips ?? 0} clip(s) end to end, as one edit`, "info");
    } catch (error) {
      onFlash(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="app">
      <header className="topbar" data-tauri-drag-region>
        <div className="brand">
          <span className="mark" />
          <b>rein</b>
          <span className="project">{state.project.name ?? "untitled"}</span>
          <span className="meta">import</span>
        </div>
        <div className="topbar-right">
          <span className="badge">
            <i className="dot" />
            {clips} clip{clips === 1 ? "" : "s"}
          </span>
        </div>
      </header>

      <main className="import">
        <section className="import-col">
          <div
            className={`dropzone ${over ? " over" : ""}`}
            onDragOver={(event) => {
              event.preventDefault();
              setOver(true);
            }}
            onDragLeave={() => setOver(false)}
            onDrop={(event) => {
              event.preventDefault();
              setOver(false);
              add(event.dataTransfer.files);
            }}
            onClick={() => picker.current?.click()}
          >
            <b>Drop video, audio, or a folder</b>
            <span className="hint-text">or click to choose · mp4, mov, mkv, webm, wav, mp3, m4a</span>
            <input
              ref={picker}
              type="file"
              multiple
              hidden
              accept="video/*,audio/*"
              onChange={(event) => {
                add(event.target.files);
                event.target.value = "";
              }}
            />
          </div>

          {dropped.length ? (
            <>
              <ul className="files">
                {dropped.map((file, index) => (
                  <li key={`${file.name}-${index}`}>
                    <span className="name">{file.name}</span>
                    <span className="size">{size(file.size)}</span>
                    <button
                      className="link"
                      onClick={() =>
                        setDropped((current) => current.filter((_, position) => position !== index))
                      }
                    >
                      remove
                    </button>
                  </li>
                ))}
              </ul>
              <div className="import-actions">
                <button className="btn primary" onClick={() => void send()} disabled={busy}>
                  {uploading === null ? "Import" : `Importing ${Math.round(uploading * 100)}%`}
                </button>
                <button className="btn" onClick={() => setDropped([])} disabled={busy}>
                  Clear
                </button>
                {uploading !== null ? (
                  <span className="upload-bar">
                    <i style={{width: `${Math.round(uploading * 100)}%`}} />
                  </span>
                ) : null}
              </div>
            </>
          ) : null}

          {result ? (
            <div className="import-result">
              {result.added.map((item) => (
                <div className="row" key={item.id}>
                  <span className="who">imported</span>
                  <code>{item.id}</code>
                  <span className="hint-text">
                    {item.kind} · {item.path}
                    {item.clip_id ? ` · clip ${item.clip_id} on ${item.track}` : ""}
                  </span>
                </div>
              ))}
              {result.skipped.map((name) => (
                <div className="row" key={name}>
                  <span className="who warn">skipped</span>
                  <code>{name}</code>
                  <span className="hint-text">not video or sound</span>
                </div>
              ))}
              {result.refused.map((item) => (
                <div className="row" key={item.file}>
                  <span className="who warn">{item.error.code}</span>
                  <code>{item.file.split("/").pop()}</code>
                  <span className="hint-text">{item.error.message}</span>
                </div>
              ))}
            </div>
          ) : null}
        </section>

        <aside className="import-col import-right">
          <h2 className="section-title">The project</h2>
          <div className="kv">
            <div className="kv-row">
              <span className="k">Clips</span>
              <span className="v">{clips}</span>
            </div>
            <div className="kv-row">
              <span className="k">Media</span>
              <span className="v">{media.length}</span>
            </div>
            <div className="kv-row">
              <span className="k">Canvas</span>
              <span className="v">
                {state.project.width ?? "?"}×{state.project.height ?? "?"} ·{" "}
                {state.project.fps ?? "?"} fps
              </span>
            </div>
            <div className="kv-row">
              <span className="k">Folder</span>
              <span className="v mono" title={state.project.path}>
                {state.project.path.split("/").slice(-2).join("/")}
              </span>
            </div>
          </div>

          {media.length ? (
            <>
              <h2 className="section-title" style={{marginTop: 18}}>
                Index
              </h2>
              {job.running ? (
                <ul className="job-lines">
                  {job.lines.slice(-6).map((line, index) => (
                    <li key={`${line}-${index}`}>{line}</li>
                  ))}
                </ul>
              ) : (
                <p className="hint-text">
                  {job.done && !job.error
                    ? "Indexed. The agent can now cut on words, shots, silences and beats."
                    : "Reads the transcript, silences, shots and beats. Cutting on silence and shots works without it."}
                </p>
              )}
              {job.error ? <div className="issue warn">{job.error}</div> : null}
              <div className="import-actions">
                <button className="btn" onClick={() => void index()} disabled={busy || job.running}>
                  {job.running ? "Indexing…" : job.done ? "Re-index" : "Index the footage"}
                </button>
              </div>
            </>
          ) : (
            <p className="hint-text">
              Nothing imported yet. Files dropped on the left are copied into the
              project's <code>assets/</code> folder and added to the timeline as one
              undoable edit each.
            </p>
          )}

          <div className="import-actions bottom">
            <button className="btn primary" onClick={onOpenEditor} disabled={busy || !clips}>
              Open the editor
            </button>
            <button
              className="btn"
              onClick={() => void relay()}
              disabled={busy || !media.length}
              title="Lay every imported file end to end on the bed, as one undoable edit"
            >
              Re-lay end to end
            </button>
          </div>
        </aside>
      </main>
    </div>
  );
}
