## What this changes

<!-- One or two sentences. If it changes behaviour, say what a user can now do. -->

## How it was checked

- [ ] `pytest -q` passes
- [ ] the change has a test that would fail without it
- [ ] if it touches the render or the preview, something was rendered for real

<!-- Anything you could not check, and why. -->

## The invariants

- [ ] all timeline maths is still in integer frames at the project's fps
- [ ] every new op has its exact inverse, and undo still steps back through history
- [ ] edits are validated before they are written, and a refusal says what to do
- [ ] `CHANGELOG.md` says what changed, under the unreleased or current version
