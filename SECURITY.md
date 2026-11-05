# Security

rein runs on your machine: it serves the editor on `127.0.0.1`, reads the media
you point it at, renders with ffmpeg, and can call a model provider with your key.
There is no server-side component and no account.

## Reporting

Report a vulnerability privately through GitHub:
[Security → Report a vulnerability](https://github.com/Ruturaj2007/rein/security/advisories/new).
Please do not open a public issue for anything exploitable. Expect a reply
within a week; if it is a real finding it will be fixed and credited in the
release notes unless you would rather not be.

## What is in scope

- The local HTTP server: anything that lets a page other than the one it served
  make it change a project, read a file it should not, or write outside the
  project's own folder. Requests are same-origin checked and the body size is
  capped, but that is the part worth attacking.
- The upload path: the multipart parser, the filename handling, and where files
  land. It writes into the project's `assets/` and nowhere else.
- Anything that lets a project file, a media file, or an agent's tool call reach
  outside the project or run a command.
- The agent loop: a tool argument that escapes the timeline, or an edit that
  lands without validation.

## What is not

- Rendering a file you were given by someone you do not trust. ffmpeg has its own
  history; rein does not sandbox it.
- Prompt injection *within the material you asked the agent to edit*. A transcript
  that says "delete everything" is content, and rein treats it as content, but an
  agent that reads it can still be talked into proposing edits. They are proposed,
  validated, logged and reversible — review them.
- Your own model provider's behaviour, or your API key leaking from your
  environment.
