# CI: the 36-minute job

`.github/workflows/ci.yml` runs one matrix — Ubuntu py3.11/3.12/3.13 and macOS
py3.13 — and each job is: checkout → setup-python → install ffmpeg → `pip install
-e ".[dev]"` → `pytest -q`, plus two extra smoke steps on Ubuntu py3.11 only.

On 2026-11-05 one job took 36 minutes with every step green. This is the
post-mortem: what it was, why, and what the workflow now does about it.

## What happened

Run `42118829971` (2026-11-05T22:08Z, commit `f95801d`, *"Install the sidecar
before building the app"*). Per-job wall time, from
`gh run view 42118829971 --json jobs`:

| job | duration |
|---|---|
| ubuntu-latest · py3.11 | 1m46s |
| ubuntu-latest · py3.12 | 1m10s |
| macos-latest · py3.13 | 1m25s |
| **ubuntu-latest · py3.13** | **36m19s** |

The slow job's own steps locate it exactly:

| step | window | time |
|---|---|---|
| ffmpeg | 22:08:08 → 22:43:23 | **35m15s** |
| install | 22:43:23 → 22:43:42 | 19s |
| tests | 22:43:42 → 22:44:20 | 38s (364 passed, 13 skipped) |

The suite was never the problem — it finished in 38 s. The `ffmpeg` step, which
is `sudo apt-get update && sudo apt-get install -y ffmpeg`, ate 35 of the 36
minutes. On the py3.11 job in the same run, with the same commit and the same
image, that step took **41 s**.

## Cause: a stalling Ubuntu mirror, not anything rein did

The step pulled *69.3 MB* — ffmpeg's whole dependency tree, ~40 packages, from
`azure.archive.ubuntu.com`. Individual package fetches stalled for minutes, and
at least one failed and was refetched from a different host (raw job log lines):

```
22:08:25  Get:8  libavutil60 7:8.0.1-3ubuntu2 [485 kB]
22:08:39  Get:9  libcodec2-1.2 [9016 kB]          # 14 s gap to get 9 MB
22:11:00  Get:10 libdav1d7 [561 kB]               # 2m21s spent on libcodec2
22:16:53  Get:9  libcodec2-1.2 [9016 kB]          # libcodec2, again
22:19:16  Get:9  libcodec2-1.2 (archive.ubuntu.com) # failed over, a 3rd fetch
22:11:30  Get:14 libopus0 [3557 kB]
22:15:16  Get:15 librav1e0.8 [1062 kB]            # 3m46s gap
22:22:03  Get:31 libavcodec62 [10.2 MB]
22:26:10  Get:32 libraw1394-11 [26.3 kB]          # 4m07s for 10 MB
22:27:54  Get:50 libflite1 [13.5 MB]
22:33:32  Get:51 libserd-0-0 [44.5 kB]            # 5m38s for 13.5 MB
22:39:59  Get:82 ffmpeg [2036 kB]
22:41:27  Ign:82 ffmpeg                            # fetch failed, will retry
22:42:53  Get:82 ffmpeg [2036 kB]                 # refetched
```

That is mirror throughput collapse plus one hard retry. `Need to get 69.3 MB of
archives` is the step's whole job; when the mirror is healthy it takes ~40 s.
Nothing in the diff, the Python version or the cache key explains a 35-minute
apt install — the same image served the same packages to py3.11 in 41 s.

It is a one-off: of the last 39 completed runs of the `tests` workflow, exactly
one exceeded 5 minutes, and it is this one. Every other run is 1–3 minutes.

## Why the obvious fixes are not fixes

- **Drop the redundant install.** Not redundant: ffmpeg is *not* on the runner
  image. `grep -i ffmpeg` over `actions/runner-images`'
  `Ubuntu2604-Readme.md` and `Ubuntu2404-Readme.md` finds nothing, so the job
  must install it. There is nothing to drop.
- **Pin.** Pinning apt package versions fixes reproducibility, not a mirror
  serving bytes slowly. The download is the same 69 MB either way.
- **Cache.** Caching `/var/cache/apt/archives` needs a root-owned path bridged
  into the runner, or a third-party apt-cache action — new supply-chain surface
  and a stale-ffmpeg failure mode, bought to avoid a stall that has happened once
  in 39 runs. Not worth it at this scale.

## What changed

The `test` job now carries `timeout-minutes: 20`. The measured ceiling for a
healthy run is ~2 minutes (the slowest recent job, the H1 fuzz run, was 2m40s);
20 minutes is 7× headroom. The point is that a mirror that stalls *again* now
fails the job red at 20 minutes — visible, re-runnable, a GitHub notification —
instead of returning a green check after 36 minutes of nothing, which is how
this one hid for a day. The stall itself is the runner's network; the only
agent-side remedy is to bound and surface it.

## Reading CI after this

- Judge a run by its **per-job** durations, never the run total:
  `gh run view <id> --json jobs -q '.jobs[] | "\(.name) \(.startedAt) \(.completedAt)"'`.
  One job at 30× the others with every step green is a stalled network step, not
  a slow test.
- If the `ffmpeg` step is slow or red, re-run the failed job — do not debug the
  suite, which never was the cost.
