from rein.comments import CommentError, add_comment, comments_path, read_comments, set_resolved

import pytest


def test_comments_round_trip(tmp_path):
    project = tmp_path / "project.json"
    assert read_comments(project) == []

    note = add_comment(project, 1.23456, " tighten this cut ", author="human")
    assert note["id"] == "n1"
    assert note["at"] == 1.235
    assert note["text"] == "tighten this cut"
    assert note["author"] == "human"
    assert note["resolved"] is False

    second = add_comment(project, 0.5, "check the music level", author="agent")
    assert second["id"] == "n2"

    assert read_comments(project, include_resolved=False) == [note, second]
    resolved = set_resolved(project, "n1", author="agent")
    assert resolved["resolved"] is True
    assert resolved["resolved_by"] == "agent"
    assert resolved["resolved_at"]
    assert read_comments(project, include_resolved=False) == [second]
    assert len(read_comments(project)) == 2

    reopened = set_resolved(project, "n1", resolved=False)
    assert reopened["resolved"] is False
    assert reopened["resolved_by"] is None
    assert reopened["resolved_at"] is None
    assert comments_path(project).exists()


def test_comment_validation(tmp_path):
    project = tmp_path / "project.json"
    with pytest.raises(CommentError) as info:
        add_comment(project, -1, "bad")
    assert info.value.code == "BAD_ARGS"
    with pytest.raises(CommentError):
        add_comment(project, 0, "   ")
    with pytest.raises(CommentError) as info:
        set_resolved(project, "nope")
    assert info.value.code == "NO_COMMENT"
    assert "none" in str(info.value)


def test_corrupt_comment_file_raises(tmp_path):
    path = comments_path(tmp_path / "project.json")
    path.parent.mkdir(parents=True)
    path.write_text("{broken", encoding="utf-8")
    with pytest.raises(CommentError) as info:
        read_comments(tmp_path / "project.json")
    assert info.value.code == "COMMENTS_UNREADABLE"
