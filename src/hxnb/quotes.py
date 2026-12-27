"""Decide what typing a quote should do in Python code."""

from __future__ import annotations

import re

# What can follow the cursor for a closing quote to be added
CLOSE_BEFORE = ")]},:;"
STRING_PREFIX = re.compile(r"(?i)(?:[rbuft]|[bft]r|r[bft])\Z")


def open_string(before: str) -> str | None:
    """Return the delimiter of the string or comment which is open at the end of text."""
    delimiter: str | None = None
    i = 0
    while i < len(before):
        char = before[i]
        if delimiter == "#":
            if char == "\n":
                delimiter = None
        elif delimiter:
            if char == "\\":
                i += 1
            elif before.startswith(delimiter, i):
                i += len(delimiter) - 1
                delimiter = None
            elif char == "\n" and len(delimiter) == 1:
                # This string was never closed
                delimiter = None
        elif char == "#":
            delimiter = "#"
        elif char in "\"'":
            delimiter = char * 3 if before.startswith(char * 3, i) else char
            i += len(delimiter) - 1
        i += 1
    return delimiter


def type_quote(before: str, after: str, quote: str) -> tuple[str, str]:
    """Work out the effect of typing a quote.

    Returns:
        The text to insert before the cursor, and the text to insert after it. If both
        are empty, the cursor should move over the quote which is already there.

    """
    delimiter = open_string(before)
    if delimiter:
        escaped = (len(before) - len(before.rstrip("\\"))) % 2 == 1
        if quote in delimiter and after.startswith(quote) and not escaped:
            return "", ""
        return quote, ""
    if after and not (after[0].isspace() or after[0] in CLOSE_BEFORE):
        return quote, ""
    if before.endswith(quote * 2):
        # The third quote in a row starts a multi-line string, unless one just ended
        return quote, "" if before.endswith(quote * 3) else quote * 3
    if before.endswith(quote):
        return quote, ""
    word = re.search(r"\w*\Z", before)
    if word and word[0] and not STRING_PREFIX.match(word[0]):
        return quote, ""
    return quote, quote


def in_empty_quotes(before: str, after: str) -> bool:
    """Determine if the cursor is between a pair of quotes with nothing inside."""
    quote = before[-1:]
    return (
        bool(quote) and quote in "\"'" and after.startswith(quote) and open_string(before) == quote
    )
