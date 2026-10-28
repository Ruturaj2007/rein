import {useEffect, useState} from "react";
import type {CompositionSpec, Selection, State} from "../types";
import {short, timecode, timeValue} from "../format";
import {GraphicPreview} from "./GraphicPreview";

function trim(value: number): string {
  return Number(value.toFixed(3)).toString();
}

function NumberField({
  label,
  value,
  onCommit,
  suffix,
  step = 0.001,
  min,
  max,
  integer = false,
  disabled = false,
}: {
  label: string;
  value: number;
  onCommit: (value: number) => void;
  suffix?: string;
  step?: number;
  min?: number;
  max?: number;
  integer?: boolean;
  disabled?: boolean;
}) {
  const [draft, setDraft] = useState(trim(value));
  const [focused, setFocused] = useState(false);

  useEffect(() => {
    if (!focused) setDraft(trim(value));
  }, [value, focused]);

  const commit = () => {
    setFocused(false);
    const parsed = Number(draft);
    if (!Number.isFinite(parsed)) {
      setDraft(trim(value));
      return;
    }
    let next = Math.min(max ?? Infinity, Math.max(min ?? -Infinity, parsed));
    if (integer) next = Math.round(next);
    setDraft(trim(next));
    if (Math.abs(next - value) > 1e-9) onCommit(next);
  };

  return (
    <div className="field">
      <label>
        {label}
        {suffix ? <span className="unit">{suffix}</span> : null}
      </label>
      <input
        className="input mono"
        type="text"
        inputMode="decimal"
        value={draft}
        step={step}
        disabled={disabled}
        onFocus={() => setFocused(true)}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={commit}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            event.currentTarget.blur();
          }
          if (event.key === "Escape") {
            setDraft(trim(value));
            event.currentTarget.blur();
          }
        }}
      />
    </div>
  );
}

function TextField({
  label,
  value,
  onCommit,
  placeholder,
  disabled = false,
}: {
  label: string;
  value: string;
  onCommit: (value: string) => void;
  placeholder?: string;
  disabled?: boolean;
}) {
  const [draft, setDraft] = useState(value);
  const [focused, setFocused] = useState(false);

  useEffect(() => {
    if (!focused) setDraft(value);
  }, [value, focused]);

  const commit = () => {
    setFocused(false);
    if (draft !== value) onCommit(draft);
  };

  return (
    <div className="field">
      <label>{label}</label>
      <input
        className="input"
        value={draft}
        placeholder={placeholder}
        disabled={disabled}
        onFocus={() => setFocused(true)}
        onChange={(event) => setDraft(event.target.value)}
        onBlur={commit}
        onKeyDown={(event) => {
          if (event.key === "Enter") {
            event.preventDefault();
            event.currentTarget.blur();
          }
          if (event.key === "Escape") {
            setDraft(value);
            event.currentTarget.blur();
          }
        }}
      />
    </div>
  );
}

function SelectField({
  label,
  value,
  options,
  onCommit,
}: {
  label: string;
  value: string;
  options: {value: string; label: string}[];
  onCommit: (value: string) => void;
}) {
  return (
    <div className="field">
      <label>{label}</label>
      <select
        className="select"
        value={value}
        onChange={(event) => onCommit(event.target.value)}
      >
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </div>
  );
}

function ColorField({
  label,
  value,
  onCommit,
}: {
  label: string;
  value: string;
  onCommit: (value: string) => void;
}) {
  const [draft, setDraft] = useState(value);
  const [focused, setFocused] = useState(false);
  const valid = /^#[0-9a-fA-F]{6}$/.test(draft);

  useEffect(() => {
    if (!focused) setDraft(value);
  }, [value, focused]);

  return (
    <div className="field">
      <label>{label}</label>
      <div className="pair">
        <input
          className="input mono"
          value={draft}
          onFocus={() => setFocused(true)}
          onChange={(event) => setDraft(event.target.value)}
          onBlur={() => {
            setFocused(false);
            if (valid && draft.toLowerCase() !== value.toLowerCase()) onCommit(draft);
            else setDraft(value);
          }}
          onKeyDown={(event) => {
            if (event.key === "Enter") {
              event.preventDefault();
              event.currentTarget.blur();
            }
          }}
        />
        <input
          className="color-well"
          type="color"
          value={valid ? draft : value}
          onChange={(event) => {
            setDraft(event.target.value);
            onCommit(event.target.value);
          }}
          aria-label={`${label} colour`}
        />
      </div>
    </div>
  );
}

function propsFor(
  spec: CompositionSpec,
  previous: Record<string, string> = {},
): Record<string, string> {
  const next: Record<string, string> = {};
  for (const [key, rule] of Object.entries(spec.props)) {
    const prior = previous[key];
    if (rule.type === "enum") {
      next[key] =
        prior && rule.values?.includes(prior)
          ? prior
          : (rule.default ?? rule.values?.[0] ?? "");
    } else if (rule.type === "color") {
      next[key] =
        prior && /^#[0-9a-fA-F]{6}$/.test(prior)
          ? prior
          : (rule.default ?? "#e8c37a");
    } else {
      next[key] =
        prior && prior.length > 0
          ? prior
          : (rule.default ?? (key === "text" ? "Untitled" : key === "name" ? "Name" : ""));
    }
  }
  return next;
}

export default function Inspector({
  state,
  selection,
  busy,
  onSelect,
  onApply,
  onSeek,
  onFlash,
}: {
  state: State;
  selection: Selection;
  busy: boolean;
  onSelect: (selection: Selection) => void;
  onApply: (op: string, args: Record<string, unknown>) => Promise<boolean>;
  onSeek: (seconds: number) => void;
  onFlash: (message: string, tone?: "error" | "info") => void;
}) {
  const timeline = state.timeline;
  const track = selection
    ? timeline?.tracks.find((item) => item.id === selection.track)
    : undefined;
  const clip = selection
    ? track?.clips.find((item) => item.id === selection.clipId)
    : undefined;
  const bedId = timeline?.tracks.find((item) => item.kind === "video")?.id;
  const trackIndex = timeline?.tracks.findIndex((item) => item.id === selection?.track) ?? -1;

  if (!clip || !track || !timeline) {
    const media = timeline?.media ?? [];
    const trackCount = timeline?.tracks.length ?? 0;
    const clips = timeline?.tracks.reduce((total, item) => total + item.clips.length, 0) ?? 0;
    return (
      <section className="card">
        <div className="card-head">
          <span className="card-title">Inspector</span>
        </div>
        <div className="inspector-empty">
          <div className="headline">Nothing selected</div>
          <div className="detail">
            Click a clip on the timeline to edit its source range, speed, fades and
            layout. Drag the body to move it; drag an edge to trim.
          </div>
          <div className="kv">
            <div className="kv-row">
              <span className="k">Project</span>
              <span className="v" title={state.project.path}>
                {state.project.name ?? "untitled"}
              </span>
            </div>
            <div className="kv-row">
              <span className="k">Duration</span>
              <span className="v">{timecode(timeline?.duration ?? 0)}</span>
            </div>
            <div className="kv-row">
              <span className="k">Canvas</span>
              <span className="v">
                {timeline ? `${timeline.width} × ${timeline.height}` : "—"}
              </span>
            </div>
            <div className="kv-row">
              <span className="k">Timeline</span>
              <span className="v">
                {clips} clips · {trackCount} tracks
              </span>
            </div>
          </div>
          {media.length ? (
            <ul className="media-list">
              {media.map((item) => (
                <li key={item.id}>
                  <span className="id">{item.id}</span>
                  <span className="path" title={item.path}>
                    {item.path.split("/").pop()}
                  </span>
                </li>
              ))}
            </ul>
          ) : null}
          {timeline && Object.keys(timeline.markers).length ? (
            <div className="kv" style={{marginTop: 10}}>
              {Object.entries(timeline.markers).map(([name, at]) => (
                <div className="kv-row" key={name}>
                  <button className="note-at" onClick={() => onSeek(at)}>
                    {name}
                  </button>
                  <span className="v">{clock(at)}</span>
                </div>
              ))}
            </div>
          ) : null}
          <div className="shortcuts">
            <kbd>space</kbd> play · <kbd>⌘Z</kbd> undo · <kbd>esc</kbd> deselect ·
            drag clips to move, edges to trim.
          </div>
        </div>
      </section>
    );
  }

  const media = timeline.media.find((item) => item.id === clip.media);
  const isGraphic = clip.kind === "graphic";
  const isAudio = clip.kind === "audio";
  const isVideo = clip.kind === "video";
  const isOverlay = isVideo && track.id !== bedId;
  const composition = isGraphic
    ? state.compositions.find((item) => item.id === clip.composition)
    : undefined;
  const props = clip.props ?? {};
  const anchors = [clip.anchor_in, clip.anchor_out].filter(Boolean) as string[];

  const setProps = (next: Record<string, string>) => {
    void onApply("set_graphic", {
      track: track.id,
      clip_id: clip.id,
      props: next,
    });
  };

  return (
    <section className="card">
      <div className="inspector-head">
        <div className="inspector-id">
          <span className={`tag ${clip.kind}`}>{clip.kind}</span>
          <span className="inspector-name" title={clip.id}>
            {isGraphic
              ? (props.text ?? props.name ?? composition?.label ?? "graphic")
              : clip.media}
          </span>
        </div>
        <button
          className="btn ghost tiny"
          onClick={() => onSelect(null)}
          title="Deselect (esc)"
        >
          Close
        </button>
      </div>
      <div className="inspector-sub">
        <span>{clip.id}</span>
        <span>{track.id}</span>
        {media ? <span title={media.path}>{media.path.split("/").pop()}</span> : null}
        {isGraphic && composition ? <span>{composition.label}</span> : null}
      </div>

      <div className="section">
        <div className="section-title">Timing</div>
        <div className="fields">
          <NumberField
            label="Start"
            value={clip.start}
            suffix="s"
            min={0}
            disabled={busy}
            onCommit={(value) =>
              void onApply("move_clip", {
                track: track.id,
                clip_id: clip.id,
                timeline_start: timeValue(value),
              })
            }
          />
          {!isGraphic ? (
            <>
              <NumberField
                label="In"
                value={clip.source_in}
                suffix="s"
                min={0}
                disabled={busy}
                onCommit={(value) =>
                  void onApply("trim_head", {
                    track: track.id,
                    clip_id: clip.id,
                    source_in: timeValue(value),
                    timeline_start: timeValue(
                      Math.max(
                        0,
                        Math.round(
                          (clip.start + (value - clip.source_in) / clip.speed) * 1000,
                        ) / 1000,
                      ),
                    ),
                  })
                }
              />
              <NumberField
                label="Out"
                value={clip.source_out}
                suffix="s"
                min={0}
                disabled={busy}
                onCommit={(value) =>
                  void onApply("trim_clip", {
                    track: track.id,
                    clip_id: clip.id,
                    source_in: timeValue(clip.source_in),
                    source_out: timeValue(value),
                  })
                }
              />
              <NumberField
                label="Speed"
                value={clip.speed}
                suffix="×"
                min={0.25}
                max={4}
                step={0.05}
                disabled={busy}
                onCommit={(value) =>
                  void onApply("set_speed", {
                    track: track.id,
                    clip_id: clip.id,
                    speed: value,
                  })
                }
              />
            </>
          ) : (
            <NumberField
              label="Duration"
              value={clip.duration ?? clip.end - clip.start}
              suffix="s"
              min={0.04}
              max={60}
              disabled={busy}
              onCommit={(value) =>
                void onApply("set_graphic", {
                  track: track.id,
                  clip_id: clip.id,
                  duration: value,
                })
              }
            />
          )}
          {anchors.length ? (
            <div className="field">
              <label>Anchor</label>
              <div className="anchor" title={anchors.join(" → ")}>
                {anchors.join(" → ")}
              </div>
            </div>
          ) : null}
        </div>
      </div>

      {isGraphic ? (
        <div className="section">
          <div className="section-title">
            Composition
            <span className="tag graphic">{composition?.label ?? "unknown"}</span>
          </div>
          <div className="fields">
            <SelectField
              label="Template"
              value={clip.composition ?? ""}
              options={state.compositions.map((item) => ({
                value: item.id,
                label: item.label,
              }))}
              onCommit={(value) => {
                const spec = state.compositions.find((item) => item.id === value);
                if (!spec) return;
                void onApply("set_graphic", {
                  track: track.id,
                  clip_id: clip.id,
                  composition: value,
                  props: propsFor(spec, props),
                });
              }}
            />
          </div>
          {composition ? (
            <div style={{marginTop: 12}}>
              <GraphicPreview
                composition={composition.id}
                props={props}
                fps={timeline.fps}
                width={timeline.width}
                height={timeline.height}
                duration={clip.duration ?? clip.end - clip.start}
              />
              <div className="fields">
                {Object.entries(composition.props).map(([key, rule]) => {
                  const valueForKey = props[key] ?? rule.default ?? "";
                  if (rule.type === "enum") {
                    return (
                      <SelectField
                        key={key}
                        label={key}
                        value={valueForKey}
                        options={(rule.values ?? []).map((option) => ({
                          value: option,
                          label: option,
                        }))}
                        onCommit={(next) => setProps({...props, [key]: next})}
                      />
                    );
                  }
                  if (rule.type === "color") {
                    return (
                      <ColorField
                        key={key}
                        label={key}
                        value={valueForKey || "#e8c37a"}
                        onCommit={(next) => setProps({...props, [key]: next})}
                      />
                    );
                  }
                  return (
                    <TextField
                      key={key}
                      label={key}
                      value={valueForKey}
                      placeholder={rule.required ? "required" : "optional"}
                      onCommit={(next) => setProps({...props, [key]: next})}
                    />
                  );
                })}
              </div>
              <div className="shortcuts" style={{marginTop: 8}}>
                Props are model state; the transparent WebM is rendered when the cut
                is exported.
              </div>
            </div>
          ) : null}
        </div>
      ) : null}

      {isVideo || isGraphic ? (
        <div className="section">
          <div className="section-title">
            {isVideo ? "Cut and layout" : "Layout"}
          </div>
          <div className="fields">
            {isVideo ? (
              <>
                <NumberField
                  label="Transition"
                  value={clip.transition_in ?? 0}
                  suffix="s"
                  min={0}
                  max={10}
                  disabled={busy}
                  onCommit={(value) =>
                    void onApply("set_transition", {
                      track: track.id,
                      clip_id: clip.id,
                      transition_in: value,
                    })
                  }
                />
                <SelectField
                  label="Blend"
                  value={clip.transition_kind ?? "dissolve"}
                  options={[
                    {value: "dissolve", label: "cross-dissolve"},
                    {value: "wipe", label: "wipe"},
                  ]}
                  onCommit={(value) =>
                    void onApply("set_transition", {
                      track: track.id,
                      clip_id: clip.id,
                      transition_kind: value,
                    })
                  }
                />
              </>
            ) : null}
            {isGraphic || isOverlay ? (
              <>
                <NumberField
                  label="X"
                  value={clip.x ?? 0}
                  suffix="px"
                  integer
                  min={0}
                  disabled={busy}
                  onCommit={(value) =>
                    void onApply("set_layout", {
                      track: track.id,
                      clip_id: clip.id,
                      x: value,
                    })
                  }
                />
                <NumberField
                  label="Y"
                  value={clip.y ?? 0}
                  suffix="px"
                  integer
                  min={0}
                  disabled={busy}
                  onCommit={(value) =>
                    void onApply("set_layout", {
                      track: track.id,
                      clip_id: clip.id,
                      y: value,
                    })
                  }
                />
                <NumberField
                  label="Scale"
                  value={clip.scale ?? 1}
                  suffix="×"
                  min={0.05}
                  max={4}
                  step={0.01}
                  disabled={busy}
                  onCommit={(value) =>
                    void onApply("set_layout", {
                      track: track.id,
                      clip_id: clip.id,
                      scale: value,
                    })
                  }
                />
                <NumberField
                  label="Opacity"
                  value={clip.opacity ?? 1}
                  min={0}
                  max={1}
                  step={0.05}
                  disabled={busy}
                  onCommit={(value) =>
                    void onApply("set_layout", {
                      track: track.id,
                      clip_id: clip.id,
                      opacity: value,
                    })
                  }
                />
              </>
            ) : null}
            {isVideo && !isOverlay ? (
              <div className="field-note">
                This is the full-frame bed. Put a clip on a stacked video track for
                picture-in-picture.
              </div>
            ) : null}
          </div>
        </div>
      ) : null}

      <div className="section">
        <div className="section-title">Fades</div>
        <div className="fields">
          <NumberField
            label="Fade in"
            value={clip.fade_in}
            suffix="s"
            min={0}
            max={10}
            step={0.05}
            disabled={busy}
            onCommit={(value) =>
              void onApply("set_fade", {
                track: track.id,
                clip_id: clip.id,
                fade_in: value,
              })
            }
          />
          <NumberField
            label="Fade out"
            value={clip.fade_out}
            suffix="s"
            min={0}
            max={10}
            step={0.05}
            disabled={busy}
            onCommit={(value) =>
              void onApply("set_fade", {
                track: track.id,
                clip_id: clip.id,
                fade_out: value,
              })
            }
          />
        </div>
      </div>

      {isAudio ? (
        <div className="section">
          <div className="section-title">Audio</div>
          <div className="fields">
            <NumberField
              label="Gain"
              value={clip.gain_db ?? 0}
              suffix="dB"
              min={-60}
              max={24}
              step={0.5}
              disabled={busy}
              onCommit={(value) =>
                void onApply("set_audio", {
                  track: track.id,
                  clip_id: clip.id,
                  gain_db: value,
                })
              }
            />
            <NumberField
              label="Duck under"
              value={clip.duck_db ?? 0}
              suffix="dB"
              min={-45}
              max={0}
              step={1}
              disabled={busy}
              onCommit={(value) =>
                void onApply("set_duck", {
                  track: track.id,
                  clip_id: clip.id,
                  duck_db: value,
                })
              }
            />
            <NumberField
              label="Duck pad"
              value={clip.duck_pad ?? 0}
              suffix="s"
              min={0}
              max={5}
              step={0.05}
              disabled={busy}
              onCommit={(value) =>
                void onApply("set_duck", {
                  track: track.id,
                  clip_id: clip.id,
                  duck_pad: value,
                })
              }
            />
            <div className="field-note">
              Ducking follows the indexed speech windows. Set 0 dB to leave the bed
              untouched.
            </div>
          </div>
        </div>
      ) : null}

      <div className="remove-row">
        <button
          className="btn danger tiny"
          disabled={busy}
          onClick={() => {
            void onApply("remove_clip", {
              track: track.id,
              clip_id: clip.id,
            }).then((ok) => {
              if (ok) {
                onSelect(null);
                onFlash("Clip removed. Undo brings it back.", "info");
              }
            });
          }}
        >
          Remove clip
        </button>
      </div>
      <div className="inspector-sub" style={{paddingBottom: 12}}>
        <span>track {trackIndex + 1}</span>
        <span>{short(clip.end - clip.start)} on screen</span>
      </div>
    </section>
  );
}

function clock(seconds: number): string {
  return timecode(seconds);
}
