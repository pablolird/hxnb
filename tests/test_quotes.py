"""Test the handling of quotes."""

from __future__ import annotations

import pytest

from hxnb.quotes import in_empty_quotes, type_quote


def type_text(typed: str, start: str = "|") -> str:
    """Type text where "|" marks the cursor, with only quotes being special."""
    before, after = start.split("|")
    for char in typed:
        if char in "\"'":
            left, right = type_quote(before, after, char)
            if left:
                before, after = before + left, right + after
            else:
                before, after = before + after[0], after[1:]
        else:
            before += char
    return f"{before}|{after}"


@pytest.mark.parametrize(
    ("typed", "start", "expected"),
    [
        ('"', "|", '"|"'),
        ('""', "|", '""|'),
        ('"""', "|", '"""|"""'),
        ('"""a\nb"""', "|", '"""a\nb"""|'),
        ("'''a'''", "|", "'''a'''|"),
        ('f"', "|", 'f"|"'),
        ('foo"', "|", 'foo"|'),
        ('"', "f(|)", 'f("|")'),
        ('"', "|abc", '"|abc'),
        # Quotes of the other kind, inside and before a string
        ('"it\'s"', "|", '"it\'s"|'),
        ("[\"it's\", '", "|", "[\"it's\", '|'"),
        # Comments, escapes, and other lines
        ("# don't \"", "|", "# don't \"|"),
        ('"a\\"b"', "|", '"a\\"b"|'),
        ('"a\\\\"', "|", '"a\\\\"|'),
        ('"', "x = 'oops\n|", 'x = \'oops\n"|"'),
        ('say "hi"', '"""\n|\n"""', '"""\nsay "hi"|\n"""'),
    ],
)
def test_type_quote(typed: str, start: str, expected: str) -> None:
    assert type_text(typed, start) == expected


def test_in_empty_quotes() -> None:
    assert in_empty_quotes('x = "', '"')
    assert not in_empty_quotes('""', '"')
    assert not in_empty_quotes('"a"', '"b"')
    assert not in_empty_quotes("", '"')
