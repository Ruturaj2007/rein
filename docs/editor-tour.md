# The editor, in five minutes

`rein preview` serves an editor for one project on localhost. It edits the same
timeline as the CLI and the agent: every click in it lands as a validated op
with an exact inverse, so undo and the op log behave the same whichever surface
made the change.

There are four surfaces to know: the **start screen** before anything is open,
and once a project is, the **stage**, the **timeline**, and the right-hand rail
— the **inspector** above the **activity** panel.

![The editor: proxy of the cut on the stage, the timeline under it, the inspector and activity rail on the right](tour-editor.png)

This page follows one throwaway project. From a folder holding three video
files:

```sh
rein new tour --media take-a.mp4 take-b.mp4 take-c.mp4 --size 1280x720
rein graphic tour/project.json --composition title --props '{"text":"The five-minute tour","subtitle":"rein editor"}' --at 1s --duration 4 --fade-in 0.4 --fade-out 0.4
rein preview tour/project.json --no-browser --port 8906
```

Open `http://localhost:8906`. Without `--no-browser`, rein opens your browser
itself.

## The start screen

![The start screen: new film fields on the left, recents and open-a-folder on the right](tour-start.png)

Shown when `rein preview` starts with no project, or when you press
**Projects** in the top bar.

- **New film** takes a name, a folder, a canvas (landscape, vertical, square)
  and a frame rate, and shows the folder it will create under the button.
  **Create project** makes it and goes straight to the import surface.
- **Recent** is every project you have opened, with its clip count and frame
  rate. A project that has moved stays listed, greyed out, saying so.
- **Open a folder** takes the path of any folder containing a `project.json`.

It answers one question — which cut am I opening, or what am I making — and
nothing else.

## The import surface

A new or empty project opens here instead of on the timeline: a drop zone for
video and audio files (or a folder), then **Index the footage** and **Open the
editor**.

Each dropped file is copied into the project's `assets/` folder and arrives on
the timeline as one undoable edit. Indexing is optional; it adds the transcript,
shots, silences and beats that word-, shot- and beat-anchored cuts need, and the
run's progress appears in the right column while it works.

## The timeline

![The timeline: a v1 lane with three clips and a gfx lane with one, beats and fades marked](tour-timeline.png)

One lane per track — `v1` is the full-frame picture bed, `gfx` holds titles and
lower thirds, stacked video tracks are picture-in-picture, `a1` is sound. The
header counts clips and tracks; **Cut pauses** and **Cut fillers** tighten the
selected clip, or the whole picture track, from the index.

- Drag a clip's body to move it.
- Drag either edge to trim. The head edge moves the clip in; the tail edge
  changes the out point.
- Click the ruler or an empty part of a lane to move the playhead. Double-click
  a clip to jump to its first frame.
- Small marks carry the edit's state: a wedge at each end is a fade, a hatched
  edge is a transition, tick marks inside a clip are indexed beats, and a shaded
  band on an audio clip is a duck window following speech.

The timing is integer frames, so what the timeline shows is what the renderer
will cut.

## The inspector

![The inspector for one selected clip: timing, layout, fades, and the remove button](tour-inspector.png)

Click a clip and the inspector becomes that clip's controls; nothing selected
shows the project's duration, canvas, clip count and media instead.

The sections follow the clip's kind:

- **Timing** — start on the timeline, source in and out, and speed.
- **Cut and layout** — transition length and blend for a video clip; x, y,
  scale and opacity for an overlay or a graphic. The bed clip says plainly that
  picture-in-picture lives on a stacked track.
- **Composition** — for a title or lower third, the template and its props,
  with a live preview.
- **Fades** — in and out, in seconds.
- **Audio** — gain, and ducking under indexed speech with its pad.
- **Remove clip** — one op; undo brings the clip back with its timing.

Each field is an op argument: typing a number is the same `move_clip`,
`trim_clip`, `set_speed`, `set_fade`, `set_layout` or `set_audio` a script would
send. The exact shapes are in [`protocol.md`](protocol.md).

## The activity panel

![The activity panel on the History tab: the op log with sequence numbers, authors and an undo](tour-activity.png)

Three tabs, sharing the space under the inspector:

- **Agent** — type what to change and press ⌘↵ (Ctrl+↵). The run shows each
  tool call it makes, and when it wants to apply an edit it stops and asks:
  **Apply**, **Decline**, **Apply all** or **Stop**. The agent reads the same
  timeline you see.
- **Notes** — pin a review note at the playhead. Notes sit beside the cut rather
  than in the op log, so the agent can read and resolve them without a note
  counting as an edit.
- **History** — the op log from `.rein/ops.jsonl`: sequence number, op, author,
  args. An undo appears as a new record naming the one it rolled back, so the
  log stays linear.

## Keys

<kbd>space</kbd> play or pause · <kbd>⌘Z</kbd> undo · <kbd>esc</kbd> deselect ·
<kbd>delete</kbd> or <kbd>backspace</kbd> remove the selected clip.

## What this window is not

The stage plays a **360p proxy**, re-rendered in the background whenever
`project.json` changes; while it catches up the strip under the picture says
*Previous cut*. The picture you deliver comes from `rein render`, and
`rein look ... --file` checks the file that was actually written, not the
timeline. The server listens on loopback only. For the first cuts to try in it
see [`quickstart.md`](quickstart.md); for the limits, [`not.md`](not.md).

*Screenshots: the served editor, 1440×1200 at 2× on macOS.*
