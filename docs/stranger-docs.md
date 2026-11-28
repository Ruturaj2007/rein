# Stranger docs checklist

The 4-week goal is *install → rendered cut with nobody's checkout*. Code is no
longer the obstacle; the obstacle is that every document in this repo assumes you
already have the repo. These steps are token-heavy and produce prose, which is
exactly what the leftover Pass quota should buy.

**Ownership rule, to stop two tracks writing the same page:** the executable
claims belong to other tracks — R9 owns "the README's first block works", P5 owns
"the install-to-cut path is real", R7 owns the release commands. This file owns
the *prose around them* and links to those, never re-states them.

- [ ] **D1. README for someone who has never seen the repo.** 60 lines maximum:
      what it is in one sentence, the one command that installs it, the one command
      that cuts something, and one screenshot. Everything else moves to `docs/`.
      Acceptance: a reader who stops after the first screen knows whether to keep
      going — and the install line is the one R9 proves.
- [ ] **D2. A quickstart with three real examples.** "Cut the silences out of a
      talk", "keep the best 60 seconds", "put a caption track on it" — each as a
      copy-pasteable block, each run at least once before it is written down, with
      the runtime and output size noted.
- [ ] **D3. Troubleshooting from the code's own refusals.** Take every refusal
      code the product can emit (validator, `OpError`, `CreateError`,
      `GraphicError`, agent errors) and write the sentence a stranger needs: what
      it means, the most likely cause, the command that fixes it. This is the
      document that decides whether a stuck user files an issue or leaves.
- [ ] **D4. The MCP page for a developer.** What `rein mcp` gives an agent that raw
      ffmpeg does not: validated ops, exact inverses, anchors. One working config
      snippet, one 20-line example that opens, edits, undoes and renders. Every
      command in it run once.
- [ ] **D5. "What rein is not."** Four short paragraphs: not a NLE, not
      text-to-video, not a Descript replacement, not a hosted service. Names the
      honest limits (no motion in the EDL, no loudness normalisation, no Windows
      app) so nobody installs it expecting the thing it does not do.
- [ ] **D6. The five-minute tour of the editor.** What the start screen, timeline,
      inspector and activity panel are for, with one screenshot each from the served
      app — the ability the wheel actually ships, and the one no document explains.

## Log

One dated line per run: step, the page, and the commands in it that were executed.
