"""Receiving uploads: a browser can only send the bytes, so the server takes them."""

import io
from pathlib import Path

import pytest

from rein.upload import (
    UploadError,
    boundary_of,
    cleanup,
    is_media_name,
    receive,
    safe_name,
)

BOUNDARY = "----rein-test-boundary"


def body(parts: list[tuple[str, str, bytes]], boundary: str = BOUNDARY) -> bytes:
    out = b""
    for field, filename, payload in parts:
        out += f"--{boundary}\r\n".encode()
        out += (
            f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
        ).encode()
        out += b"Content-Type: application/octet-stream\r\n\r\n"
        out += payload + b"\r\n"
    out += f"--{boundary}--\r\n".encode()
    return out


CONTENT_TYPE = f"multipart/form-data; boundary={BOUNDARY}"


def feed(data: bytes, dest: Path, *, chunk: int = 64, length: int | None = None) -> dict:
    return receive(
        io.BytesIO(data),
        content_length=len(data) if length is None else length,
        content_type=CONTENT_TYPE,
        dest_dir=dest,
        chunk=chunk,
    )


# -- the header bits -----------------------------------------------------


def test_boundary_from_content_type():
    assert boundary_of(CONTENT_TYPE) == BOUNDARY
    assert boundary_of(f'multipart/form-data; boundary="{BOUNDARY}"') == BOUNDARY
    assert boundary_of("multipart/form-data; boundary=abc; charset=utf-8") == "abc"


def test_boundary_refusals():
    with pytest.raises(UploadError) as caught:
        boundary_of("application/json")
    assert caught.value.code == "NOT_MULTIPART"
    with pytest.raises(UploadError) as caught:
        boundary_of("multipart/form-data")
    assert caught.value.code == "NO_BOUNDARY"


def test_safe_name_strips_paths_and_junk():
    assert safe_name("take-a.mp4") == "take-a.mp4"
    assert safe_name("/Users/me/film/take a.mp4") == "take a.mp4"
    assert safe_name("..\\..\\windows\\evil.mp4") == "evil.mp4"
    assert safe_name("../../etc/passwd") == "passwd"
    assert safe_name("") == "upload"
    assert safe_name("...") == "upload"
    assert safe_name("semi;colon|pipe.mp4") == "semi_colon_pipe.mp4"


def test_safe_name_keeps_the_extension_on_a_long_name():
    name = safe_name("a" * 200 + ".mp4")
    assert len(name) <= 120 and name.endswith(".mp4")


def test_is_media_name():
    assert is_media_name("take.MP4") and is_media_name("music.wav")
    assert not is_media_name("screenshot.png")
    assert not is_media_name("project.json")


# -- the body ------------------------------------------------------------


def test_receive_one_file(tmp_path):
    payload = b"not really an mp4, but bytes are bytes"
    result = feed(body([("files", "take-a.mp4", payload)]), tmp_path)
    assert [path.name for path in result["saved"]] == ["take-a.mp4"]
    assert result["saved"][0].read_bytes() == payload
    assert result["skipped"] == []


def test_receive_keeps_files_apart(tmp_path):
    result = feed(
        body(
            [
                ("files", "a.mp4", b"A" * 100),
                ("files", "b.wav", b"B" * 50),
                ("files", "c.mp4", b"C" * 10),
            ]
        ),
        tmp_path,
    )
    assert [path.name for path in result["saved"]] == ["a.mp4", "b.wav", "c.mp4"]
    assert result["saved"][0].read_bytes() == b"A" * 100
    assert result["saved"][2].read_bytes() == b"C" * 10


@pytest.mark.parametrize("chunk", [1, 7, 64, 4096])
def test_receive_survives_any_chunk_size(tmp_path, chunk):
    """A boundary can land across two reads; the parser has to hold its tail."""
    payload = bytes(range(256)) * 4
    result = feed(body([("files", "a.mp4", payload)]), tmp_path, chunk=chunk)
    assert result["saved"][0].read_bytes() == payload


def test_receive_without_a_length(tmp_path):
    data = body([("files", "a.mp4", b"x" * 200)])
    result = receive(
        io.BytesIO(data),
        content_length=None,
        content_type=CONTENT_TYPE,
        dest_dir=tmp_path,
        chunk=32,
    )
    assert result["saved"][0].read_bytes() == b"x" * 200


def test_receive_without_length_too_large(tmp_path):
    data = body([("files", "a.mp4", b"x" * 4096)])
    with pytest.raises(UploadError) as caught:
        receive(
            io.BytesIO(data),
            content_length=None,
            content_type=CONTENT_TYPE,
            dest_dir=tmp_path,
            chunk=256,
            max_bytes=1024,
        )
    assert caught.value.code == "TOO_LARGE"


def test_receive_refuses_by_length_before_reading(tmp_path):
    data = body([("files", "a.mp4", b"x" * 100)])
    with pytest.raises(UploadError) as caught:
        receive(
            io.BytesIO(data),
            content_length=10_000_000,
            content_type=CONTENT_TYPE,
            dest_dir=tmp_path,
            max_bytes=1024,
        )
    assert caught.value.code == "TOO_LARGE"
    assert "rein add" in caught.value.hint
    assert list(tmp_path.iterdir()) == []


def test_receive_skips_files_that_are_not_media(tmp_path):
    result = feed(
        body(
            [
                ("files", "cover.png", b"PNG"),
                ("files", "take-a.mp4", b"MP4"),
                ("files", "notes.txt", b"hello"),
            ]
        ),
        tmp_path,
    )
    assert [path.name for path in result["saved"]] == ["take-a.mp4"]
    assert result["skipped"] == ["cover.png", "notes.txt"]
    assert [path.name for path in tmp_path.iterdir()] == ["take-a.mp4"]


def test_receive_refuses_a_drop_with_nothing_usable(tmp_path):
    with pytest.raises(UploadError) as caught:
        feed(body([("files", "shot.png", b"PNG")]), tmp_path)
    assert caught.value.code == "NO_MEDIA"
    assert "stills" in caught.value.hint


def test_receive_never_overwrites(tmp_path):
    (tmp_path / "take-a.mp4").write_bytes(b"earlier")
    result = feed(body([("files", "take-a.mp4", b"later")]), tmp_path)
    assert [path.name for path in result["saved"]] == ["take-a-2.mp4"]
    assert (tmp_path / "take-a.mp4").read_bytes() == b"earlier"
    assert (tmp_path / "take-a-2.mp4").read_bytes() == b"later"


def test_receive_ignores_a_preamble_and_a_missing_closing_boundary(tmp_path):
    data = b"junk nobody asked for\r\n" + body([("files", "a.mp4", b"payload")])
    result = feed(data, tmp_path)
    assert result["saved"][0].read_bytes() == b"payload"

    truncated = body([("files", "a.mp4", b"payload")]).rsplit(b"\r\n--", 1)[0]
    result = feed(truncated, tmp_path / "second")
    assert result["saved"][0].read_bytes() == b"payload"


def test_receive_accepts_an_encoded_filename(tmp_path):
    raw = (
        f"--{BOUNDARY}\r\n"
        "Content-Disposition: form-data; name=\"files\"; "
        "filename*=UTF-8''take%20a%20(1).mp4\r\n"
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode() + b"payload\r\n" + f"--{BOUNDARY}--\r\n".encode()
    result = feed(raw, tmp_path)
    assert result["saved"][0].name == "take a (1).mp4"


def test_receive_creates_the_destination(tmp_path):
    dest = tmp_path / "assets" / "nested"
    result = feed(body([("files", "a.mp4", b"x")]), dest)
    assert result["saved"][0].parent == dest


def test_cleanup_removes_what_it_can(tmp_path):
    keep = tmp_path / "keep.mp4"
    keep.write_bytes(b"x")
    cleanup([keep, tmp_path / "gone.mp4"])
    assert not keep.exists()
