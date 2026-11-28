from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import tempfile
import time
import wave
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from .media import MediaError, probe
from .project import load_project

INDEX_DIR = ".rein"
SCHEMA_VERSION = 2

DEFAULT_MODEL = "small.en"
# hesitation noises a filler cut can drop whole: ASR writes the same sound as
# "uh", "er", "ah" or "hmm", and only the ones matching here are flagged.
FILLER_RE = re.compile(r"(u+m+|u+h+|u+h*m+|e+r+m*|h+m+|m+|a+h+|a+h*m+|e+h+)")

Progress = Callable[[str], None]


class IndexBuildError(RuntimeError):
    """Indexing failed in a way the user can act on.

    ``code`` is a stable identifier the CLI prints and tests assert; ``hint`` is
    the one sentence saying what to do. Both are optional, so the dozen call
    sites that only have a message keep working unchanged.
    """

    def __init__(self, message: str, code: str | None = None, hint: str | None = None):
        self.message = message
        self.code = code
        self.hint = hint
        super().__init__(message)


_SCHEMA = """
CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE media (
  id TEXT PRIMARY KEY,
  path TEXT NOT NULL,
  sha256 TEXT NOT NULL,
  duration_ms INTEGER NOT NULL,
  fps REAL,
  width INTEGER,
  height INTEGER,
  has_audio INTEGER NOT NULL,
  indexed_at TEXT NOT NULL
);

CREATE TABLE words (
  media_id TEXT NOT NULL,
  idx INTEGER NOT NULL,
  start_ms INTEGER NOT NULL,
  end_ms INTEGER NOT NULL,
  text TEXT NOT NULL,
  norm TEXT NOT NULL,
  is_filler INTEGER NOT NULL DEFAULT 0,
  speaker TEXT,
  PRIMARY KEY (media_id, idx)
);

CREATE TABLE sentences (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  media_id TEXT NOT NULL,
  start_word INTEGER NOT NULL,
  end_word INTEGER NOT NULL,
  start_ms INTEGER NOT NULL,
  end_ms INTEGER NOT NULL,
  text TEXT NOT NULL
);
CREATE INDEX idx_sentences_media ON sentences(media_id, start_ms);

CREATE TABLE shots (
  media_id TEXT NOT NULL,
  idx INTEGER NOT NULL,
  start_ms INTEGER NOT NULL,
  end_ms INTEGER NOT NULL,
  caption TEXT,
  PRIMARY KEY (media_id, idx)
);

CREATE TABLE silences (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  media_id TEXT NOT NULL,
  start_ms INTEGER NOT NULL,
  end_ms INTEGER NOT NULL
);
CREATE INDEX idx_silences_media ON silences(media_id, start_ms);

CREATE TABLE chapters (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  media_id TEXT NOT NULL,
  idx INTEGER NOT NULL,
  start_ms INTEGER NOT NULL,
  end_ms INTEGER NOT NULL,
  title TEXT NOT NULL
);
CREATE INDEX idx_chapters_media ON chapters(media_id, idx);

CREATE TABLE beat_grid (
  media_id TEXT PRIMARY KEY,
  bpm REAL NOT NULL,
  strength REAL NOT NULL
);

CREATE TABLE beats (
  media_id TEXT NOT NULL,
  idx INTEGER NOT NULL,
  time_ms INTEGER NOT NULL,
  PRIMARY KEY (media_id, idx)
);
CREATE INDEX idx_beats_media ON beats(media_id, time_ms);

CREATE VIRTUAL TABLE transcript_fts USING fts5(
  media_id UNINDEXED, sent_id UNINDEXED, text, tokenize = 'porter unicode61'
);

CREATE VIRTUAL TABLE shots_fts USING fts5(
  media_id UNINDEXED, shot_idx UNINDEXED, caption
);
"""

_MEDIA_TABLES = ("words", "sentences", "shots", "silences", "chapters", "beats", "beat_grid")

_MODEL_CACHE: dict[tuple[str, str, str], object] = {}


def db_path(project_dir: Path) -> Path:
    return project_dir / INDEX_DIR / "index.sqlite"


def frames_dir(project_dir: Path, media_id: str) -> Path:
    return project_dir / INDEX_DIR / "frames" / media_id


def connect(db: Path) -> sqlite3.Connection:
    db.parent.mkdir(parents=True, exist_ok=True)
    try:
        conn = sqlite3.connect(db)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        _ensure_schema(conn)
    except sqlite3.OperationalError as exc:
        if "fts5" in str(exc).lower():
            raise IndexBuildError(
                "this SQLite build has no FTS5 support; the transcript search cannot work"
            ) from exc
        raise IndexBuildError(f"could not open index {db}: {exc}") from exc
    return conn


def _ensure_schema(conn: sqlite3.Connection) -> None:
    row = conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='meta'"
    ).fetchone()
    version = None
    if row is not None:
        meta = conn.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
        if meta is not None:
            try:
                version = int(meta["value"])
            except ValueError:
                version = None
    if version == SCHEMA_VERSION:
        return
    if version == 1:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS beat_grid (
              media_id TEXT PRIMARY KEY,
              bpm REAL NOT NULL,
              strength REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS beats (
              media_id TEXT NOT NULL,
              idx INTEGER NOT NULL,
              time_ms INTEGER NOT NULL,
              PRIMARY KEY (media_id, idx)
            );
            CREATE INDEX IF NOT EXISTS idx_beats_media ON beats(media_id, time_ms);
            UPDATE meta SET value = '2' WHERE key = 'schema_version';
            """
        )
        conn.commit()
        return
    for table in (
        "transcript_fts",
        "shots_fts",
        "chapters",
        "silences",
        "shots",
        "sentences",
        "words",
        "beats",
        "beat_grid",
        "media",
        "meta",
    ):
        conn.execute(f"DROP TABLE IF EXISTS {table}")
    conn.executescript(_SCHEMA)
    conn.execute(
        "INSERT INTO meta(key, value) VALUES('schema_version', ?)", (str(SCHEMA_VERSION),)
    )
    conn.execute("INSERT INTO meta(key, value) VALUES('created_at', ?)", (_now(),))
    conn.commit()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _emit(progress: Progress | None, message: str) -> None:
    if progress is not None:
        progress(message)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_word(text: str) -> str:
    return re.sub(r"[^a-z0-9']", "", text.lower()).strip("'")


def is_filler(norm: str) -> bool:
    return bool(FILLER_RE.fullmatch(norm))


def index_project(
    project_path: str | Path,
    force: bool = False,
    progress: Progress | None = None,
) -> dict:
    """Build or refresh `.rein/index.sqlite` next to the project file.

    Media whose sha256 is unchanged are skipped unless ``force`` is set.
    Returns a summary dict for the CLI.
    """
    started = time.time()
    project_path = Path(project_path)
    project = load_project(project_path)
    base = project_path.parent
    db = db_path(base)
    conn = connect(db)
    indexed: list[dict] = []
    skipped: list[str] = []
    model_warned = False
    try:
        for media in project.media:
            source = Path(media.path)
            if not source.is_absolute():
                source = base / source
            if not source.exists():
                raise IndexBuildError(f"media '{media.id}' not found: {source}")
            digest = sha256_file(source)
            row = conn.execute(
                "SELECT sha256, path FROM media WHERE id = ?", (media.id,)
            ).fetchone()
            media_frames = frames_dir(base, media.id)
            if row is not None and row["sha256"] == digest and not force:
                if row["path"] != media.path:
                    with conn:
                        conn.execute(
                            "UPDATE media SET path = ? WHERE id = ?", (media.path, media.id)
                        )
                if _frames_needed(source, media_frames):
                    _emit(progress, f"{media.id}: caching frames")
                    _extract_frames(source, media_frames)
                _emit(progress, f"{media.id}: checking beat grid")
                _ensure_beats(conn, media.id, source)
                skipped.append(media.id)
                continue

            _emit(progress, f"{media.id}: probing")
            try:
                info = probe(source)
            except MediaError as exc:
                raise IndexBuildError(str(exc)) from exc

            words: list[dict] = []
            silences: list[tuple[int, int]] = []
            beat_grid: tuple[float, list[int], float] = (0.0, [], 0.0)
            if info.has_audio:
                with tempfile.TemporaryDirectory(prefix="rein-index-") as tmp:
                    wav = Path(tmp) / "audio.wav"
                    _emit(progress, f"{media.id}: extracting audio")
                    _extract_audio(source, wav)
                    if not model_warned:
                        model_warned = True
                        if not model_is_cached():
                            _emit(
                                progress,
                                f"whisper model {model_name()!r} is not cached yet: the first "
                                "index downloads about 460 MB, this can take a few minutes",
                            )
                    _emit(progress, f"{media.id}: transcribing {info.duration:.1f}s")
                    words = transcribe_wav(wav)
                    _emit(progress, f"{media.id}: detecting beats")
                    samples = _read_wav(wav)
                    beat_grid = detect_beats(samples, 16000)
                _emit(progress, f"{media.id}: detecting silences")
                silences = detect_silences(source, info.duration)

            sentences = group_sentences(words)

            shots: list[tuple[int, int]] = []
            frames = 0
            if info.has_video:
                _emit(progress, f"{media.id}: detecting shots")
                shots = detect_shots(source, info.duration)
                _emit(progress, f"{media.id}: caching frames")
                frames = _extract_frames(source, media_frames)
            elif media_frames.exists():
                shutil.rmtree(media_frames)

            duration_ms = int(round(info.duration * 1000))
            chapters = build_chapters(silences, duration_ms) if info.has_audio else []

            _write_media(
                conn,
                media_id=media.id,
                display_path=media.path,
                digest=digest,
                info=info,
                words=words,
                sentences=sentences,
                shots=shots,
                silences=silences,
                chapters=chapters,
                beat_grid=beat_grid,
            )
            indexed.append(
                {
                    "id": media.id,
                    "duration_s": round(info.duration, 3),
                    "words": len(words),
                    "sentences": len(sentences),
                    "shots": len(shots),
                    "silences": len(silences),
                    "chapters": len(chapters),
                    "beats": len(beat_grid[1]),
                    "frames": frames,
                }
            )

        keep_ids = {media.id for media in project.media}
        for row in list(conn.execute("SELECT id FROM media")):
            if row["id"] in keep_ids:
                continue
            with conn:
                _delete_media_rows(conn, row["id"])
                conn.execute("DELETE FROM media WHERE id = ?", (row["id"],))
            stale_frames = frames_dir(base, row["id"])
            if stale_frames.exists():
                shutil.rmtree(stale_frames)
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('options', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (json.dumps({"whisper": model_name()}),),
        )
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('updated_at', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (_now(),),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "db": str(db),
        "indexed": indexed,
        "skipped": skipped,
        "elapsed_s": round(time.time() - started, 2),
    }


def model_name() -> str:
    return os.environ.get("REIN_WHISPER_MODEL", DEFAULT_MODEL)


def model_is_cached() -> bool:
    """Whether the whisper weights are already on disk.

    A first `rein index` downloads about 460 MB with no rein-side output for
    minutes, which reads as a hang. This is what lets the CLI warn before it
    starts. It looks where `rein doctor` looks and matches loosely, because
    huggingface stores a repo as ``models--<org>--<name>``.
    """
    name = model_name()
    # A local directory or an explicit path is the user's own model: no download.
    if os.sep in name or Path(name).exists():
        return True
    hub = Path(os.environ.get("HF_HOME") or (Path.home() / ".cache" / "huggingface")) / "hub"
    if not hub.is_dir():
        return False
    return any(name in entry.name for entry in hub.glob("models--*faster-whisper*"))


def _frames_needed(source: Path, media_frames: Path) -> bool:
    if any(media_frames.glob("f_*.jpg")):
        return False
    try:
        return probe(source).has_video
    except MediaError:
        return False


def _run_ffmpeg(cmd: list[str], what: str) -> subprocess.CompletedProcess:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        tail = (result.stderr or result.stdout).strip()[-1200:]
        raise IndexBuildError(f"{what} failed:\n{tail}")
    return result


def _extract_audio(source: Path, wav: Path) -> None:
    _run_ffmpeg(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(wav),
        ],
        f"audio extraction for {source.name}",
    )


def _read_wav(wav: Path):
    try:
        import numpy as np
    except ImportError as exc:
        raise IndexBuildError("numpy is required for transcription") from exc
    with wave.open(str(wav), "rb") as handle:
        if handle.getnchannels() != 1 or handle.getsampwidth() != 2:
            raise IndexBuildError(f"unexpected audio layout in {wav.name}")
        raw = handle.readframes(handle.getnframes())
    return np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0


def _get_model():
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:
        # Transcription is the `index` extra, so a plain `pip install rein-video`
        # reaches this line on first index. Say what to install rather than what
        # module was missing: the module name is not something a user can act on.
        raise IndexBuildError(
            "transcription needs the optional `index` extra: "
            'pip install "rein-video[index]" '
            '(from a checkout: pip install -e ".[index]")'
        ) from exc
    name = model_name()
    device = os.environ.get("REIN_WHISPER_DEVICE", "cpu")
    compute = os.environ.get("REIN_WHISPER_COMPUTE", "int8")
    key = (name, device, compute)
    if key not in _MODEL_CACHE:
        try:
            _MODEL_CACHE[key] = WhisperModel(name, device=device, compute_type=compute)
        except Exception as exc:
            # The first index downloads the weights (~460 MB); offline, or behind
            # a proxy that blocks huggingface, that fails deep inside the library
            # with a traceback that names no rein concept. Say what to do instead.
            raise IndexBuildError(
                f"could not load the whisper model {name!r}: {exc}",
                code="MODEL_UNAVAILABLE",
                hint=(
                    "the first `rein index` downloads about 460 MB from Hugging Face — "
                    "check the network, or set REIN_WHISPER_MODEL to a model already cached"
                ),
            ) from exc
    return _MODEL_CACHE[key]


def transcribe_wav(wav: Path) -> list[dict]:
    model = _get_model()
    audio = _read_wav(wav)
    segments, _info = model.transcribe(
        audio,
        word_timestamps=True,
        vad_filter=False,
        condition_on_previous_text=False,
    )
    words: list[dict] = []
    for segment in segments:
        for word in segment.words or []:
            text = word.word.strip()
            if not text:
                continue
            start_ms = int(round(word.start * 1000))
            end_ms = max(start_ms, int(round(word.end * 1000)))
            norm = normalize_word(text)
            words.append(
                {
                    "start_ms": start_ms,
                    "end_ms": end_ms,
                    "text": text,
                    "norm": norm,
                    "is_filler": int(bool(norm) and is_filler(norm)),
                }
            )
    return words


def group_sentences(words: list[dict], pause_ms: int = 600) -> list[dict]:
    sentences: list[dict] = []
    current: list[int] = []

    def flush() -> None:
        if not current:
            return
        first, last = current[0], current[-1]
        text = " ".join(words[i]["text"] for i in current)
        sentences.append(
            {
                "start_word": first,
                "end_word": last,
                "start_ms": words[first]["start_ms"],
                "end_ms": words[last]["end_ms"],
                "text": text,
            }
        )
        current.clear()

    for i, word in enumerate(words):
        current.append(i)
        terminal = word["text"].rstrip().endswith((".", "!", "?"))
        gap = None
        if i + 1 < len(words):
            gap = words[i + 1]["start_ms"] - word["end_ms"]
        if terminal or (gap is not None and gap > pause_ms):
            flush()
    flush()
    return sentences


def detect_beats(
    samples, sample_rate: int, min_bpm: float = 50.0, max_bpm: float = 200.0
) -> tuple[float, list[int], float]:
    """Estimate a tempo and beat grid from an onset-strength envelope."""
    import numpy as np

    duration = len(samples) / float(sample_rate) if sample_rate else 0.0
    if duration < 0.5:
        return 120.0, [], 0.0

    hop, frame = 512, 1024
    frame_count = max(1, len(samples) // hop - 1)
    usable = min(len(samples) - frame, (frame_count - 1) * hop)
    if usable < frame:
        return 120.0, [], 0.0
    starts = np.arange(max(1, usable // hop), dtype=np.int64) * hop
    frames = np.stack(
        [samples[int(start) : int(start) + frame] for start in starts], axis=1
    )
    energy = np.sqrt(np.mean(np.square(frames, dtype=np.float64), axis=0))
    log_energy = np.log(energy + 1e-9)
    onset = np.maximum(np.diff(log_energy), 0.0)
    onset = np.convolve(onset, np.ones(3) / 3, mode="same")
    if np.allclose(onset, 0):
        return 120.0, [], 0.0

    fps = sample_rate / hop
    min_lag = max(2, int(fps * 60 / max_bpm))
    max_lag = min(len(onset) - 1, int(fps * 60 / min_bpm))
    if max_lag <= min_lag:
        return 120.0, [], 0.0

    centered = onset - np.mean(onset)
    padded = 1 << (2 * len(centered) - 1).bit_length()
    spectrum = np.fft.rfft(centered, n=padded)
    autocorrelation = np.fft.irfft(spectrum * np.conjugate(spectrum))[: len(onset)]
    candidate = np.zeros_like(autocorrelation)
    candidate[min_lag : max_lag + 1] = autocorrelation[min_lag : max_lag + 1]
    if candidate.max() <= 0:
        return 120.0, [], 0.0
    peak = int(np.argmax(candidate))
    lag_float = float(peak)
    if min_lag < peak < max_lag:
        left, middle, right = (
            float(candidate[peak - 1]),
            float(candidate[peak]),
            float(candidate[peak + 1]),
        )
        denominator = left - 2 * middle + right
        if denominator != 0:
            lag_float = peak - 0.5 * (right - left) / denominator
        lag_float = max(float(min_lag), min(lag_float, float(max_lag)))
    bpm = float(fps * 60 / lag_float)
    strength = float(candidate[peak] / max(autocorrelation[0], 1e-9))

    lag = max(1, int(round(lag_float)))
    phases = np.arange(lag, dtype=np.float64)
    indices = np.floor(phases[:, None] + np.arange(len(onset) // lag) * lag_float).astype(int)
    valid = indices < len(onset)
    phase_scores = np.where(valid, onset[np.clip(indices, 0, len(onset) - 1)], 0).sum(axis=1)
    phase = int(np.argmax(phase_scores))
    beat_frames = np.floor(phase + np.arange(len(onset) // lag) * lag_float)
    beat_ms = np.round(beat_frames * hop * 1000 / sample_rate).astype(int)
    return round(bpm, 2), [int(value) for value in beat_ms], round(strength, 3)


def detect_silences(source: Path, duration: float) -> list[tuple[int, int]]:
    result = _run_ffmpeg(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-i",
            str(source),
            "-af",
            "silencedetect=noise=-35dB:d=0.4",
            "-f",
            "null",
            os.devnull,
        ],
        f"silence detection for {source.name}",
    )
    silences: list[tuple[int, int]] = []
    start: float | None = None
    for line in result.stderr.splitlines():
        match = re.search(r"silence_start:\s*(-?[\d.]+)", line)
        if match:
            start = max(0.0, float(match.group(1)))
            continue
        match = re.search(r"silence_end:\s*(-?[\d.]+)", line)
        if match and start is not None:
            end = min(duration, float(match.group(1)))
            if end > start:
                silences.append((int(round(start * 1000)), int(round(end * 1000))))
            start = None
    if start is not None:
        end_ms = int(round(duration * 1000))
        start_ms = int(round(start * 1000))
        if end_ms > start_ms:
            silences.append((start_ms, end_ms))
    return silences


def detect_shots(
    source: Path, duration: float, threshold: float = 0.3, min_shot_s: float = 0.3
) -> list[tuple[int, int]]:
    result = _run_ffmpeg(
        [
            "ffmpeg",
            "-hide_banner",
            "-nostats",
            "-i",
            str(source),
            "-vf",
            f"select='gt(scene,{threshold})',metadata=print:file=-",
            "-an",
            "-f",
            "null",
            os.devnull,
        ],
        f"shot detection for {source.name}",
    )
    cuts: list[float] = []
    pending: float | None = None
    for line in result.stdout.splitlines():
        match = re.search(r"pts_time:\s*([\d.]+)", line)
        if match:
            pending = float(match.group(1))
            continue
        if "lavfi.scene_score" in line and pending is not None:
            cuts.append(pending)
            pending = None
    cuts.sort()
    duration_ms = int(round(duration * 1000))
    boundaries = [0]
    for cut in cuts:
        cut_ms = int(round(cut * 1000))
        if cut_ms <= boundaries[-1] + int(min_shot_s * 1000):
            continue
        if cut_ms >= duration_ms - int(min_shot_s * 1000):
            continue
        boundaries.append(cut_ms)
    boundaries.append(duration_ms)
    return [
        (start, end)
        for start, end in zip(boundaries, boundaries[1:])
        if end > start
    ] or [(0, duration_ms)]


def _extract_frames(source: Path, directory: Path) -> int:
    if directory.exists():
        shutil.rmtree(directory)
    directory.mkdir(parents=True)
    _run_ffmpeg(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(source),
            "-vf",
            "fps=2,scale=640:-2",
            "-q:v",
            "5",
            str(directory / "f_%06d.jpg"),
        ],
        f"frame cache for {source.name}",
    )
    return len(list(directory.glob("f_*.jpg")))


def build_chapters(
    silences: list[tuple[int, int]], duration_ms: int, min_pause_ms: int = 2500
) -> list[dict]:
    boundaries = [0]
    for start, end in sorted(silences, key=lambda item: item[1]):
        if end - start < min_pause_ms:
            continue
        if end < boundaries[-1] + 3000:
            continue
        if end > duration_ms - 500:
            continue
        boundaries.append(end)
    boundaries.append(duration_ms)
    chapters = []
    for idx, (start, end) in enumerate(zip(boundaries, boundaries[1:])):
        if end <= start:
            continue
        chapters.append(
            {"idx": len(chapters), "start_ms": start, "end_ms": end, "title": f"Ch {idx + 1}"}
        )
    return chapters


def _delete_media_rows(conn: sqlite3.Connection, media_id: str) -> None:
    for table in _MEDIA_TABLES:
        conn.execute(f"DELETE FROM {table} WHERE media_id = ?", (media_id,))
    for table in ("transcript_fts", "shots_fts"):
        conn.execute(
            f"DELETE FROM {table} WHERE rowid IN (SELECT rowid FROM {table} WHERE media_id = ?)",
            (media_id,),
        )


def _ensure_beats(conn, media_id: str, source: Path) -> None:
    row = conn.execute("SELECT has_audio FROM media WHERE id = ?", (media_id,)).fetchone()
    if row is None or not row["has_audio"]:
        return
    if conn.execute("SELECT 1 FROM beat_grid WHERE media_id = ?", (media_id,)).fetchone():
        return
    _emit(None, f"{media_id}: detecting beats")
    with tempfile.TemporaryDirectory(prefix="rein-beats-") as tmp:
        wav = Path(tmp) / "audio.wav"
        _extract_audio(source, wav)
        beat_grid = detect_beats(_read_wav(wav), 16000)
    with conn:
        _write_beats(conn, media_id, beat_grid)


def _write_beats(conn, media_id: str, beat_grid: tuple[float, list[int], float]) -> None:
    bpm, beat_ms, strength = beat_grid
    conn.execute(
        "INSERT OR REPLACE INTO beat_grid(media_id, bpm, strength) VALUES(?, ?, ?)",
        (media_id, bpm, strength),
    )
    conn.execute("DELETE FROM beats WHERE media_id = ?", (media_id,))
    if beat_ms:
        conn.executemany(
            "INSERT INTO beats(media_id, idx, time_ms) VALUES(?, ?, ?)",
            [(media_id, idx, time_ms) for idx, time_ms in enumerate(beat_ms)],
        )


def _write_media(
    conn: sqlite3.Connection,
    *,
    media_id: str,
    display_path: str,
    digest: str,
    info,
    words: list[dict],
    sentences: list[dict],
    shots: list[tuple[int, int]],
    silences: list[tuple[int, int]],
    chapters: list[dict],
    beat_grid: tuple[float, list[int], float],
) -> None:
    with conn:
        _delete_media_rows(conn, media_id)
        conn.execute(
            "INSERT INTO media(id, path, sha256, duration_ms, fps, width, height, has_audio, indexed_at) "
            "VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                media_id,
                display_path,
                digest,
                int(round(info.duration * 1000)),
                info.fps,
                info.width,
                info.height,
                int(info.has_audio),
                _now(),
            ),
        )
        if words:
            conn.executemany(
                "INSERT INTO words(media_id, idx, start_ms, end_ms, text, norm, is_filler, speaker) "
                "VALUES(?, ?, ?, ?, ?, ?, ?, NULL)",
                [
                    (
                        media_id,
                        idx,
                        word["start_ms"],
                        word["end_ms"],
                        word["text"],
                        word["norm"],
                        word["is_filler"],
                    )
                    for idx, word in enumerate(words)
                ],
            )
        for sentence in sentences:
            cursor = conn.execute(
                "INSERT INTO sentences(media_id, start_word, end_word, start_ms, end_ms, text) "
                "VALUES(?, ?, ?, ?, ?, ?)",
                (
                    media_id,
                    sentence["start_word"],
                    sentence["end_word"],
                    sentence["start_ms"],
                    sentence["end_ms"],
                    sentence["text"],
                ),
            )
            conn.execute(
                "INSERT INTO transcript_fts(media_id, sent_id, text) VALUES(?, ?, ?)",
                (media_id, cursor.lastrowid, sentence["text"]),
            )
        if shots:
            conn.executemany(
                "INSERT INTO shots(media_id, idx, start_ms, end_ms, caption) VALUES(?, ?, ?, ?, NULL)",
                [(media_id, idx, start, end) for idx, (start, end) in enumerate(shots)],
            )
        if silences:
            conn.executemany(
                "INSERT INTO silences(media_id, start_ms, end_ms) VALUES(?, ?, ?)",
                [(media_id, start, end) for start, end in silences],
            )
        if chapters:
            conn.executemany(
                "INSERT INTO chapters(media_id, idx, start_ms, end_ms, title) VALUES(?, ?, ?, ?, ?)",
                [
                    (media_id, chapter["idx"], chapter["start_ms"], chapter["end_ms"], chapter["title"])
                    for chapter in chapters
                ],
            )
        _write_beats(conn, media_id, beat_grid)
