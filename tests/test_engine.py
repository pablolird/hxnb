"""Test the engine on its own, especially where it differs from Helix on purpose."""

from __future__ import annotations

import pytest

from hxnb.engine import INSERT, NORMAL, Editor, type_keys


def run(source: str, *keys: str) -> Editor:
    editor = Editor()
    editor.load(source, 0, 1)
    type_keys(editor, list(keys))
    return editor


@pytest.mark.parametrize(
    ("source", "keys", "expected"),
    [
        ("a\nb", "jxd", "a"),
        ("a\nb", "%d", ""),
        ("a\nb", "xyjp", "a\nb\na"),
        ("a\nb", "jxdp", "a\nb"),
        ("only", "xd", ""),
        ("ab", "xrz", "zz"),
        ("a  # x", "J", "a  # x"),
    ],
)
def test_last_line(source: str, keys: str, expected: str) -> None:
    assert run(source, *keys).source == expected


def test_append_to_empty_cell() -> None:
    # Helix would start a second line here, which is not useful in a cell
    assert run("", "a", "x", "esc").source == "x"


def test_moving_past_the_edges_requests_another_cell() -> None:
    assert ("next-cell", None) in run("a\nb", "j", "j").effects
    assert ("previous-cell", None) in run("a\nb", "k").effects
    assert not run("a\nb", "v", "j", "j").effects


def test_open_line_indents() -> None:
    editor = run("def f(x):  # note", "o")
    assert (editor.source, editor.cursor) == ("def f(x):  # note\n    ", 22)


def test_repeat_change() -> None:
    assert run("one two", "e", "c", "x", "esc", "w", ".").source == "x x"


def test_brackets_in_strings_are_ignored() -> None:
    assert run("f(')', x)", "l", "l", "m", "i", "(", "d").source == "f()"
    assert run("f(')', x)", "l", "m", "m", "d").source == "f(')', x"


def test_registers() -> None:
    assert run("ab", '"', "a", "y", "l", "y", '"', "a", "p").source == "aba"
    editor = run("ab", '"', "+", "y")
    assert editor.effects == [("copy", "a")]
    editor = run("ab", '"', "+", "p")
    assert editor.effects == [("paste-after", 1)]


def test_escape_cancels_pending_keys() -> None:
    editor = run("ab", "2", "m", "i")
    assert editor.status == "NOR 2mi"
    type_keys(editor, ["esc", "d"])
    assert (editor.source, editor.mode) == ("b", NORMAL)


def test_unsupported_keys_explain_themselves() -> None:
    assert "multiple cursors" in str(run("ab", "C").effects)


KEYS = [*"hjklwbeWBEGgmiaftrvxXdcypPRuU%;_~`<>J.0123456789\"'()[]{} ñ", "esc", "ret", "tab", "A-;", "A-.", "A-x", "c-a", "c-x", "c-c", "left", "home", "end"]  # fmt: skip


@pytest.mark.parametrize("seed", range(8))
def test_any_keys_leave_a_valid_state(seed: int) -> None:
    import random

    rng = random.Random(seed)
    for _ in range(250):
        source = rng.choice(["", "\n", "a", "a\n", "def f(x):\n\n\treturn 'ñ(' # (", "\n\n x\n"])
        editor = Editor()
        editor.load(source, 0, 1)
        keys = []
        for _ in range(40):
            keys.append(rng.choice(KEYS))
            type_keys(editor, keys[-1:])
            size = len(editor.text)
            assert editor.text.endswith("\n"), (source, keys)
            assert 0 <= editor.start < editor.end <= size + (editor.mode == INSERT), (source, keys)
            assert 0 <= editor.cursor <= len(editor.source), (source, keys)
