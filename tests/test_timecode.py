import pytest

from rein.timecode import offset_frames, parse_seconds, seconds_to_frames, split_anchor


@pytest.mark.parametrize(
    "literal,expected",
    [
        ("0s", 0.0),
        ("2.5s", 2.5),
        ("90s", 90.0),
        ("1m30s", 90.0),
        ("1m0.5s", 60.5),
        ("1h2m3s", 3723.0),
        ("00:01:30.500", 90.5),
        ("00:00:00", 0.0),
    ],
)
def test_parse_seconds(literal, expected):
    assert parse_seconds(literal) == pytest.approx(expected)


@pytest.mark.parametrize(
    "expr,base,offset",
    [
        ("1.5s", "1.5s", None),
        ("marker:drop+0.5s", "marker:drop", "+0.5s"),
        ("clip:c1.end-2f", "clip:c1.end", "-2f"),
        ("00:01:00", "00:01:00", None),
    ],
)
def test_split_anchor(expr, base, offset):
    assert split_anchor(expr) == (base, offset)


def test_offset_frames():
    assert offset_frames("+0.5s", 30) == 15
    assert offset_frames("-2f", 30) == -2
    assert offset_frames("+100ms", 30) == 3
    assert offset_frames("-1m", 30) == -1800


def test_seconds_to_frames_rounds():
    assert seconds_to_frames(1.0, 30) == 30
    assert seconds_to_frames(0.999, 30) == 30


def test_parse_seconds_rejects_garbage():
    with pytest.raises(ValueError):
        parse_seconds("soon")
