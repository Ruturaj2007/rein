# The index degradation study — H3

Generated 2026-11-29 09:42 UTC by `scripts/index-degradation.py` (rein 0.13.1 · Python 3.14.7 · Darwin arm64).

## What was measured

The media index is faster-whisper's transcript, and every `word:<media>:<n>.start`
anchor in a plan is a pointer into the recognizer's word list. Degraded audio can
break an index in two ways: the words come out wrong (visible as text, summarised as
word error rate), or the recognizer emits a *different number* of words, so index `n`
points at the wrong word while still resolving cleanly. This study measures both, on
synthetic speech degraded along six axes, through the real `index_project`.

## Method

- One script, 136 words, spoken once by macOS `say -v Samantha` at 48000 Hz mono.
  The script is the ground truth: the spoken word sequence is exactly the text.
- Clean take transcribed with rein's own path (faster-whisper `small.en`, cpu/int8) and
  aligned to the script; the clean alignment is the address map. Every address is an
  integer index a person would have written after indexing the clean take.
- Nineteen degraded variants, each built from the clean take with ffmpeg: additive white
  noise at 30/20/15/10/5/0 dB SNR (noise gain computed from measured speech and noise RMS,
  not guessed from an `anoisesrc` amplitude), hard clipping at +6/+12/+20 dB, an 8 kHz
  sample rate with and without a telephone highpass, an 8 kHz mu-law (g.711) round trip,
  two single echoes, two distant-mic levels, and three combinations (phone-in-a-cafe,
  noise+echo, and the worst case).
- Each variant is indexed in its own project via the real `index_project(force=True)`,
  and the words are read back out of `index.sqlite`.
- Metrics per variant: **WER** (Levenshtein over normalized words vs the script);
  **anchor hit / wrong / refused** — for each clean address, whether the same integer
  index on the variant exists (not *refused*), still names the same spoken word (*hit*),
  or silently names another (*wrong*); and the start-time **drift** in ms on the hits
(one frame at 30 fps is 33.3 ms).

## Results

Clean baseline: the recognizer emitted **136 words** of 136 spoken
(**2.2% WER** against the script — the floor; on TTS `small.en` writes
the hesitation "uh" as "ah", among other small slips). Its own addresses are
**100% hit** against themselves by construction.

| variant | planted | in the file, as measured | words | WER | anchor hit | wrong | refused | drift p50 | drift p95 |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|
| `clean` | the un-degraded take | 136 words indexed | 136 | 2.2% | 100% | 0% | 0% | 0 ms | 0 ms |
| `snr30` | white noise at 30 dB SNR | measured SNR 30.0 dB | 137 | 3.7% | 89% | 11% | 0% | 0 ms | 20 ms |
| `snr20` | white noise at 20 dB SNR | measured SNR 20.0 dB | 136 | 3.7% | 98% | 2% | 0% | 0 ms | 20 ms |
| `snr15` | white noise at 15 dB SNR | measured SNR 15.0 dB | 136 | 3.7% | 98% | 2% | 0% | 0 ms | 20 ms |
| `snr10` | white noise at 10 dB SNR | measured SNR 10.0 dB | 136 | 5.1% | 96% | 4% | 0% | 0 ms | 20 ms |
| `snr5` | white noise at 5 dB SNR | measured SNR 5.0 dB | 135 | 4.4% | 65% | 34% | 1% | 0 ms | 20 ms |
| `snr0` | white noise at 0 dB SNR | measured SNR 0.0 dB | 136 | 6.6% | 87% | 13% | 0% | 0 ms | 40 ms |
| `clip6` | driven +6 dB, int16 saturated (hard clip) | 1.4% samples at full scale | 136 | 2.9% | 99% | 1% | 0% | 0 ms | 20 ms |
| `clip12` | driven +12 dB, int16 saturated (hard clip) | 10.3% samples at full scale | 136 | 2.9% | 99% | 1% | 0% | 0 ms | 20 ms |
| `clip20` | driven +20 dB, int16 saturated (hard clip) | 41.1% samples at full scale | 136 | 2.9% | 99% | 1% | 0% | 0 ms | 40 ms |
| `band8k` | 8 kHz sample rate, 300 Hz highpass (telephone) | 136 words indexed | 136 | 2.9% | 99% | 1% | 0% | 0 ms | 20 ms |
| `resample8k` | 8 kHz sample rate, no highpass (Nyquist 4 kHz) | 136 words indexed | 136 | 2.9% | 99% | 1% | 0% | 0 ms | 40 ms |
| `mulaw8k` | 8 kHz mu-law round trip (g.711) | 136 words indexed | 136 | 2.2% | 99% | 1% | 0% | 0 ms | 20 ms |
| `echo60` | single echo, 60 ms / 0.4 decay | 136 words indexed | 136 | 1.5% | 100% | 0% | 0% | 20 ms | 40 ms |
| `echo120` | single echo, 120 ms / 0.35 decay | 136 words indexed | 136 | 2.2% | 99% | 1% | 0% | 20 ms | 60 ms |
| `quiet20` | -20 dB (distant mic) | -20.0 dB vs clean | 136 | 3.7% | 98% | 2% | 0% | 0 ms | 40 ms |
| `quiet35` | -35 dB (very distant mic) | -35.0 dB vs clean | 136 | 3.7% | 98% | 2% | 0% | 0 ms | 20 ms |
| `cafe10` | 10 dB SNR then g.711 mu-law (phone in a cafe) | 136 words indexed | 136 | 4.4% | 97% | 3% | 0% | 0 ms | 20 ms |
| `call5` | 5 dB SNR then 120 ms echo | 139 words indexed | 139 | 11.8% | 34% | 66% | 0% | 20 ms | 40 ms |
| `bad0` | 0 dB SNR then 8 kHz band-limit (worst case) | 137 words indexed | 137 | 11.8% | 52% | 48% | 0% | 0 ms | 40 ms |

### What the numbers say

- **Worst transcript: `call5` at 11.8% WER**
  (5 dB SNR then 120 ms echo), 139 words emitted for 136 spoken.
- **Noise ladder, WER vs nominal SNR:** 30 dB → 4%, 20 dB → 4%, 15 dB → 4%, 10 dB → 5%, 5 dB → 4%, 0 dB → 7%.
- **The silent failure is the address sliding.** The row that mis-points the most
  addresses is `call5` at **66% wrong**
  (88 of 133 clean addresses now name a
  different spoken word): those anchors resolve and cut in the wrong place.
- **WER understates the damage to a plan.** `call5` reads
  11.8% WER, but 66% of clean addresses
  now name a different word: one insertion or deletion shifts every later address, so a
  per-word error rate is not a per-address one. Refusal — the loud failure, an index past
  the end of the list — barely happens: 1 address(es) refused across all
  19 variants. The mode that bites is the quiet one.
- **When an address still lands, its time is intact.** Drift on the hits is 0 ms at the
  median and at most 60 ms at p95 — the audio does
  not move, so only the *numbering* slips, never the clock.

## Limits

- One voice (macOS Samantha), one script, one accent, one recognizer (`small.en`). These
  are synthetic conditions; a real speaker, an accent or a large-v3 model shifts every
  number here.
- Noise is white and stationary. Real rooms have coloured, non-stationary noise and
  competing speech, which is harder than anything in this table.
- The `say` voice reads the exact text, so there is no disfluency, overlap or crosstalk —
  the three things that break real transcription hardest and are absent by construction.
- WER counts the reference's own slips (the `uh`/`ah` case) as errors for every variant
  equally; the clean WER is the floor to read the rest against, not zero.
- Ground-truth word *times* are the clean index's times, so drift is measured against the
  recognizer's own baseline on clean audio, not against human-labelled timings.
- Clipping is measured as the fraction of samples at full scale; the ear's threshold for
  audible distortion is not modelled.
- Wall clock for the whole study: 154.2 s.

### One address, two indexes, in frames

The address of the last word the clean take recognised, resolved with the real
`resolve_anchor` against each index — the frame a plan would cut on.

| index | expression | script word | resolved frame |
|---|---|---|---|
| clean | `word:take:135.start` | honestly | 1180 |
| call5 | `word:take:135.start` | honestly | 1148 |
