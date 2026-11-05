import {useState} from "react";
import {createProject, openProject} from "../api";
import type {Workspace} from "../types";

const CANVASES = [
  {label: "1920 × 1080 · landscape", width: 1920, height: 1080},
  {label: "1080 × 1920 · vertical", width: 1080, height: 1920},
  {label: "1080 × 1080 · square", width: 1080, height: 1080},
];

const RATES = [24, 30, 60];

export default function Start({
  workspace,
  onOpened,
  onFlash,
  busy,
  setBusy,
}: {
  workspace: Workspace;
  onOpened: (created: boolean) => void;
  onFlash: (message: string, tone?: "error" | "info") => void;
  busy: boolean;
  setBusy: (busy: boolean) => void;
}) {
  const [name, setName] = useState("cut-01");
  const [directory, setDirectory] = useState(workspace.default_dir);
  const [canvas, setCanvas] = useState(0);
  const [fps, setFps] = useState(30);
  const [path, setPath] = useState("");
  const home = workspace.default_dir.replace(/\/Documents\/.*$/, "");
  const resolved = directory ? `${directory.replace(/\/+$/, "")}/${name || "cut-01"}` : "";
  const shown = home && resolved.startsWith(home) ? `~${resolved.slice(home.length)}` : resolved;

  const create = async () => {
    setBusy(true);
    try {
      const choice = CANVASES[canvas];
      await createProject({
        name,
        directory,
        fps,
        width: choice.width,
        height: choice.height,
      });
      onOpened(true);
    } catch (error) {
      onFlash(error instanceof Error ? error.message : String(error));
    } finally {
      setBusy(false);
    }
  };

  const open = async (target: string) => {
    if (!target.trim()) {
      onFlash("a project is a folder with a project.json in it", "info");
      return;
    }
    setBusy(true);
    try {
      await openProject(target.trim());
      onOpened(false);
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
          <span className="project">start</span>
        </div>
        <div className="topbar-right">
          <span className="badge">
            <i className="dot" />
            {workspace.recents.length ? `${workspace.recents.length} recent` : "nothing open"}
          </span>
        </div>
      </header>

      <main className="start">
        <section className="card start-new">
          <div className="card-head">
            <span className="card-title">New film</span>
            <span className="hint-text">the folder is made, then you drop footage in</span>
          </div>

          <div className="start-body">
            <div className="fields">
              <div className="field">
                <label>Name</label>
                <input
                  className="input"
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Enter") void create();
                  }}
                  placeholder="cut-01"
                />
              </div>
              <div className="field">
                <label>Folder</label>
                <input
                  className="input mono"
                  value={directory}
                  onChange={(event) => setDirectory(event.target.value)}
                  spellCheck={false}
                  title={directory}
                />
              </div>
              <div className="field">
                <label>Canvas</label>
                <select
                  className="select"
                  value={canvas}
                  onChange={(event) => setCanvas(Number(event.target.value))}
                >
                  {CANVASES.map((choice, index) => (
                    <option key={choice.label} value={index}>
                      {choice.label}
                    </option>
                  ))}
                </select>
              </div>
              <div className="field">
                <label>Frame rate</label>
                <select
                  className="select"
                  value={fps}
                  onChange={(event) => setFps(Number(event.target.value))}
                >
                  {RATES.map((rate) => (
                    <option key={rate} value={rate}>
                      {rate} fps
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="field">
              <label />
              <div className="start-actions">
                <button
                  className="btn primary"
                  onClick={() => void create()}
                  disabled={busy || !name.trim()}
                >
                  Create project
                </button>
                <span className="hint-text mono" title={resolved}>
                  {shown}
                </span>
              </div>
            </div>
          </div>
        </section>

        <aside className="start-side">
          {workspace.error ? (
            <div className="issue">
              <span className="code">{workspace.error.code}</span>
              {workspace.error.message}
              {workspace.error.hint ? <div className="hint">{workspace.error.hint}</div> : null}
            </div>
          ) : null}

          <h2 className="section-title">Recent</h2>
          {workspace.recents.length ? (
            <ul className="recents">
              {workspace.recents.map((entry) => (
                <li key={entry.path}>
                  <button
                    className="recent"
                    onClick={() => void open(entry.path)}
                    disabled={busy || !entry.exists}
                    title={entry.exists ? entry.path : `${entry.path} is not there any more`}
                  >
                    <span className="recent-name">{entry.name}</span>
                    <span className="recent-meta">
                      {entry.exists
                        ? `${entry.clips ?? 0} clip${entry.clips === 1 ? "" : "s"}${
                            entry.fps ? ` · ${entry.fps} fps` : ""
                          }`
                        : "moved or deleted"}
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="hint-text">Nothing yet. Projects you open are remembered here.</p>
          )}

          <h2 className="section-title">Open a folder</h2>
          <div className="start-open">
            <input
              className="input mono"
              value={path}
              onChange={(event) => setPath(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter") void open(path);
              }}
              placeholder="/a/folder/with/project.json"
              spellCheck={false}
            />
            <button className="btn" onClick={() => void open(path)} disabled={busy}>
              Open
            </button>
          </div>

          <div className="start-note">
            <b>Drop footage, get a first cut.</b> Every import is one undoable edit,
            and the agent works on the same timeline you do.
          </div>
        </aside>
      </main>
    </div>
  );
}
