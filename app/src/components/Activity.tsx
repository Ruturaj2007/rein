import {useState} from "react";
import {post} from "../api";
import type {AgentState, State} from "../types";
import {ago, compact, timecode} from "../format";

type Tab = "agent" | "notes" | "history";
type SimpleResult = {ok: boolean; error?: {code?: string; message?: string}};

const AGENT_LABEL: Record<AgentState["status"], string> = {
  idle: "Idle",
  running: "Running",
  waiting: "Waiting for you",
  done: "Done",
  error: "Failed",
  stopped: "Stopped",
};

export default function Activity({
  state,
  playhead,
  onRefresh,
  onFlash,
  onSeek,
}: {
  state: State;
  playhead: number;
  onRefresh: () => Promise<void>;
  onFlash: (message: string, tone?: "error" | "info") => void;
  onSeek: (seconds: number) => void;
}) {
  const [tab, setTab] = useState<Tab>("agent");
  const [prompt, setPrompt] = useState("");
  const [sending, setSending] = useState(false);
  const [noteText, setNoteText] = useState("");
  const [pinning, setPinning] = useState(false);

  const agent = state.agent;
  const agentBusy = agent.status === "running" || agent.status === "waiting";
  const unresolved = state.comments.filter((note) => !note.resolved).length;
  const notes = [...state.comments].sort(
    (a, b) => Number(a.resolved) - Number(b.resolved) || a.at - b.at,
  );

  const startAgent = async () => {
    const text = prompt.trim();
    if (!text || sending) return;
    setSending(true);
    try {
      const result = await post<SimpleResult>("/api/agent", {prompt: text});
      if (!result.ok) {
        onFlash(`${result.error?.code ?? "AGENT"}: ${result.error?.message ?? "could not start"}`);
        return;
      }
      setPrompt("");
      await onRefresh();
    } catch (error) {
      onFlash(error instanceof Error ? error.message : String(error));
    } finally {
      setSending(false);
    }
  };

  const decide = async (decision: "y" | "n" | "a" | "stop") => {
    try {
      const result = await post<SimpleResult>("/api/agent/decision", {decision});
      if (!result.ok) {
        onFlash(`${result.error?.code ?? "AGENT"}: ${result.error?.message ?? "no decision"}`);
      }
      await onRefresh();
    } catch (error) {
      onFlash(error instanceof Error ? error.message : String(error));
    }
  };

  const pinNote = async () => {
    const text = noteText.trim();
    if (!text || pinning) return;
    setPinning(true);
    try {
      const result = await post<SimpleResult>("/api/comment", {
        at: playhead,
        text,
      });
      if (!result.ok) {
        onFlash(`${result.error?.code ?? "NOTE"}: ${result.error?.message ?? "could not pin"}`);
        return;
      }
      setNoteText("");
      await onRefresh();
    } catch (error) {
      onFlash(error instanceof Error ? error.message : String(error));
    } finally {
      setPinning(false);
    }
  };

  const resolveNote = async (id: string, resolved: boolean) => {
    try {
      const result = await post<SimpleResult>("/api/comment/resolve", {
        id,
        resolved,
      });
      if (!result.ok) {
        onFlash(`${result.error?.code ?? "NOTE"}: ${result.error?.message ?? "could not update"}`);
      }
      await onRefresh();
    } catch (error) {
      onFlash(error instanceof Error ? error.message : String(error));
    }
  };

  return (
    <section className="card">
      <div className="card-head">
        <span className="card-title">Activity</span>
      </div>
      <div className="tabs">
        <button
          className={`tab ${tab === "agent" ? "active" : ""}`}
          onClick={() => setTab("agent")}
        >
          Agent
          {agent.pending ? <span className="count">1</span> : null}
        </button>
        <button
          className={`tab ${tab === "notes" ? "active" : ""}`}
          onClick={() => setTab("notes")}
        >
          Notes
          {unresolved ? <span className="count">{unresolved}</span> : null}
        </button>
        <button
          className={`tab ${tab === "history" ? "active" : ""}`}
          onClick={() => setTab("history")}
        >
          History
        </button>
      </div>

      {tab === "agent" ? (
        <div className="panel">
          <div className="agent-status">
            <span className={`state ${agent.status}`}>{AGENT_LABEL[agent.status]}</span>
            <span>{agent.model ?? "model from .env"}</span>
          </div>
          <div className="agent-prompt">
            <textarea
              className="textarea"
              value={prompt}
              placeholder="Tell the agent what to change. It reads the transcript, shots and beats before it edits."
              onChange={(event) => setPrompt(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
                  event.preventDefault();
                  void startAgent();
                }
              }}
            />
            <div className="agent-row">
              <span className="note-meta">⌘↵ to run</span>
              <button
                className="btn primary"
                onClick={() => void startAgent()}
                disabled={sending || agentBusy || !prompt.trim()}
              >
                {agentBusy ? "Running" : "Run agent"}
              </button>
            </div>
          </div>

          {agent.pending ? (
            <div className="approval">
              <div className="kicker">Waiting for approval</div>
              <div className="what">
                <b>{agent.pending.op}</b>
              </div>
              <div className="detail">{compact(agent.pending.args, 260)}</div>
              <div className="buttons">
                <button className="btn primary tiny" onClick={() => void decide("y")}>
                  Apply
                </button>
                <button className="btn tiny" onClick={() => void decide("n")}>
                  Decline
                </button>
                <button className="btn tiny" onClick={() => void decide("a")}>
                  Apply all
                </button>
                <button className="btn danger tiny" onClick={() => void decide("stop")}>
                  Stop
                </button>
              </div>
            </div>
          ) : null}

          {agent.events.length ? (
            <ol className="agent-events">
              {agent.events.slice(-14).map((event, index) => (
                <li key={`${event.step ?? index}-${event.tool ?? "event"}`}>
                  <span className="step">{event.step ?? index + 1}</span>
                  <span className={`tool ${event.ok ? "" : "err"}`}>
                    {event.tool ?? "event"}
                  </span>
                  {event.args && Object.keys(event.args).length ? (
                    <span className="args">{compact(event.args, 120)}</span>
                  ) : null}
                  {!event.ok && event.error ? (
                    <span className="failure">
                      {event.error.code ? `${event.error.code}: ` : ""}
                      {event.error.message}
                    </span>
                  ) : null}
                </li>
              ))}
            </ol>
          ) : null}

          {agent.summary ? (
            <div className="agent-note">{agent.summary}</div>
          ) : null}
          {agent.error ? (
            <div className="agent-note error">
              <span className="code">{agent.error.code}</span>
              {agent.error.message}
            </div>
          ) : null}
        </div>
      ) : null}

      {tab === "notes" ? (
        <div className="panel">
          <div className="notes-compose">
            <textarea
              className="textarea"
              value={noteText}
              placeholder="Pin a review note at the playhead. The agent can read and resolve it."
              onChange={(event) => setNoteText(event.target.value)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
                  event.preventDefault();
                  void pinNote();
                }
              }}
            />
            <div className="agent-row">
              <button className="note-at" onClick={() => onSeek(playhead)}>
                {timecode(playhead)}
              </button>
              <button
                className="btn tiny"
                onClick={() => void pinNote()}
                disabled={pinning || !noteText.trim()}
              >
                Pin note
              </button>
            </div>
          </div>
          {notes.length ? (
            <ol className="notes-list">
              {notes.map((note) => (
                <li key={note.id} className={note.resolved ? "resolved" : ""}>
                  <div className="note-head">
                    <button className="note-at" onClick={() => onSeek(note.at)}>
                      {timecode(note.at)}
                    </button>
                    <span className="note-meta">
                      {note.author} · {note.id}
                    </span>
                  </div>
                  <div className="note-text">{note.text}</div>
                  <div className="note-actions">
                    <button onClick={() => void resolveNote(note.id, !note.resolved)}>
                      {note.resolved ? "Reopen" : "Resolve"}
                    </button>
                  </div>
                </li>
              ))}
            </ol>
          ) : (
            <div className="agent-note">
              No notes yet. A note stays with the cut, outside the op log, so the
              agent can act on it without it counting as an edit.
            </div>
          )}
        </div>
      ) : null}

      {tab === "history" ? (
        <div className="panel">
          <div className="agent-status">
            <span className="state">Op log</span>
            <span>.rein/ops.jsonl</span>
          </div>
          {state.ops.length ? (
            <ol className="history-list">
              {state.ops.map((record) => (
                <li key={record.seq} className={record.rolled_back ? "rolled" : ""}>
                  <div className="history-head">
                    <span className="history-op">
                      <b>{record.note ?? record.op}</b>
                      {record.note ? <span> · {record.op}</span> : null}
                    </span>
                    <span className="history-meta">
                      #{record.seq} {record.author} · {ago(record.ts)}
                    </span>
                  </div>
                  {record.note ? null : (
                    <div className="history-note">{compact(record.args, 120)}</div>
                  )}
                  {record.undoes ? (
                    <div className="undo-arrow">undoes #{record.undoes}</div>
                  ) : null}
                </li>
              ))}
            </ol>
          ) : (
            <div className="agent-note">
              No edits yet. Every edit from the page, the CLI, the agent or MCP lands
              here with an inverse.
            </div>
          )}
          <div className="shortcuts" style={{marginTop: 10}}>
            An undo appends a new record naming the edit it rolled back, so the log
            stays linear.
          </div>
        </div>
      ) : null}
    </section>
  );
}
