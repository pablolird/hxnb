"""A single-selection implementation of the Helix editing model.

This module knows nothing about terminals or notebooks: it maps ``(text, selection,
key)`` to ``(text, selection)``, which makes it possible to test it directly against
the real ``hx`` binary (see ``tests/test_against_helix.py``).

Conventions, which follow Helix's own:

* A selection is an ``(anchor, head)`` pair of positions *between* characters. It is
  always at least one character wide, and the block cursor sits on the last character
  inside the head end of it.
* The text always ends with a newline. Notebook cells do not, so ``load`` adds one and
  ``source`` removes it again. This is what makes line-wise edits on the last line work.
"""

from __future__ import annotations

import re
from bisect import bisect_right
from dataclasses import dataclass, field

NORMAL, SELECT, INSERT = "NOR", "SEL", "INS"
INDENT = "    "
TAB_WIDTH = 4
OPENERS = {"(": ")", "[": "]", "{": "}", "<": ">"}
CLOSERS = {v: k for k, v in OPENERS.items()}
QUOTES = "\"'`"

# Keys which wait for at least one more key
PREFIXES = {
    "g", "m", "[", "]", " ", '"', "r", "f", "t", "F", "T",
    "mi", "ma", "ms", "md", "mr",
}  # fmt: skip

UNSUPPORTED = {
    "s": "select-in-selection needs multiple cursors",
    "S": "split needs multiple cursors",
    "C": "multiple cursors are not supported",
    "A-s": "split needs multiple cursors",
    "A-C": "multiple cursors are not supported",
    "K": "keep-selections needs multiple cursors",
    "&": "align needs multiple cursors",
    "q": "macros are not supported",
    "Q": "macros are not supported",
    "A-o": "tree-sitter selections are not supported",
    "A-i": "tree-sitter selections are not supported",
}


def category(ch: str) -> str:
    """Classify a character for word motions."""
    if ch in "\n\r":
        return "eol"
    if ch.isspace():
        return "space"
    if ch.isalnum() or ch == "_":
        return "word"
    return "punct"


def is_boundary(a: str, b: str, long: bool) -> bool:
    """Determine if there is a word boundary between two characters."""
    ca, cb = category(a), category(b)
    if long and {ca, cb} == {"word", "punct"}:
        return False
    return ca != cb


def pair_for(ch: str) -> tuple[str, str]:
    """Return the opening and closing characters for a surround character."""
    if ch in OPENERS:
        return ch, OPENERS[ch]
    if ch in CLOSERS:
        return CLOSERS[ch], ch
    return ch, ch


def code_regions(text: str) -> list[tuple[int, int, str]]:
    """Find strings and comments, so brackets inside them can be ignored."""
    regions = []
    pattern = re.compile(
        r"#[^\n]*"
        r'|"""(?:\\.|[^\\])*?(?:"""|\Z)'
        r"|'''(?:\\.|[^\\])*?(?:'''|\Z)"
        r'|"(?:\\.|[^"\\\n])*(?:"|(?=\n)|\Z)'
        r"|'(?:\\.|[^'\\\n])*(?:'|(?=\n)|\Z)",
        re.DOTALL,
    )
    for match in pattern.finditer(text):
        kind = "comment" if match[0].startswith("#") else "string"
        regions.append((match.start(), match.end(), kind))
    return regions


@dataclass
class Insertion:
    """Remembers how insert mode was entered."""

    key: str
    pos: int
    text: str
    # The selection which "i" and "a" preserve
    keep: tuple[int, int] | None = None


@dataclass
class Editor:
    """The state of the editor."""

    text: str = "\n"
    anchor: int = 0
    head: int = 1
    mode: str = NORMAL
    is_code: bool = True

    pending: str = ""
    count_str: str = ""
    register: str | None = None
    registers: dict[str, str] = field(default_factory=dict)
    last_motion: tuple[str, str, int] | None = None
    insertion: Insertion | None = None
    last_insert: tuple[str, str] | None = None
    goal: tuple[int, int] | None = None  # cursor position, desired column
    # Actions for the host application to perform, as (name, argument)
    effects: list[tuple[str, object]] = field(default_factory=list)

    # ---------------------------------------------------------------- Host interface

    def load(self, source: str, anchor: int, head: int) -> None:
        """Load text without its final newline, and a selection."""
        self.text = source + "\n"
        self.set(anchor, head)

    @property
    def source(self) -> str:
        """The text, without the final newline which :meth:`load` added."""
        return self.text[:-1] if self.text.endswith("\n") else self.text

    @property
    def status(self) -> str:
        """The mode, along with any partially entered command."""
        register = f'"{self.register}' if self.register else ""
        waiting = register + self.count_str + self.pending.replace(" ", "␣")
        return f"{self.mode} {waiting}" if waiting else self.mode

    @property
    def waiting(self) -> bool:
        """Determine if a command has been partially entered."""
        return bool(self.pending or self.count_str or self.register)

    def cancel(self) -> None:
        """Forget any partially entered command."""
        self.pending = self.count_str = ""
        self.register = None

    def effect(self, name: str, arg: object = None) -> None:
        """Ask the host application to do something."""
        self.effects.append((name, arg))

    # -------------------------------------------------------------- Selection basics

    @property
    def start(self) -> int:
        """The lower end of the selection."""
        return min(self.anchor, self.head)

    @property
    def end(self) -> int:
        """The upper end of the selection."""
        return max(self.anchor, self.head)

    @property
    def cursor(self) -> int:
        """The position of the character under the block cursor."""
        return self.head - 1 if self.head > self.anchor else self.head

    @property
    def selected(self) -> str:
        """The selected text."""
        return self.text[self.start : self.end]

    def set(self, anchor: int, head: int) -> None:
        """Set the selection, ensuring it is in range and at least one wide."""
        size = len(self.text)
        self.anchor = max(0, min(anchor, size))
        self.head = max(0, min(head, size))
        if self.anchor == self.head:
            if self.head == size:
                self.anchor = self.head = max(0, size - 1)
            self.head += 1

    def put(self, pos: int, extend: bool | None = None) -> None:
        """Move the block cursor to a character, extending in select mode."""
        pos = max(0, min(pos, len(self.text) - 1))
        if extend is None:
            extend = self.mode == SELECT
        if not extend:
            self.set(pos, pos + 1)
            return
        anchor = self.anchor
        if self.head >= anchor and pos < anchor:
            anchor += 1
        elif self.head < anchor and pos >= anchor:
            anchor -= 1
        self.set(anchor, pos + 1 if anchor <= pos else pos)

    def replace(self, start: int, end: int, new: str) -> None:
        """Replace a span of text, leaving the selection alone."""
        self.text = self.text[:start] + new + self.text[end:]
        if not self.text.endswith("\n"):
            self.text += "\n"

    def change(self, edits: list[tuple[int, int, str]]) -> None:
        """Apply non-overlapping edits, moving the selection along with the text."""

        def move(pos: int, after: bool) -> int:
            offset = 0
            for start, end, new in edits:
                if start == end == pos:
                    offset += len(new) if after else 0
                elif end <= pos:
                    offset += len(new) - (end - start)
                elif start < pos:
                    # The position was inside the replaced text
                    return start + offset + (len(new) if after else 0)
            return pos + offset

        edits = sorted(edits)
        forward = self.anchor < self.head
        anchor, head = move(self.anchor, forward), move(self.head, not forward)
        for start, end, new in reversed(edits):
            self.replace(start, end, new)
        self.set(anchor, head)

    # -------------------------------------------------------------------------- Lines

    def line_starts(self) -> list[int]:
        """Return the start of each line, including the empty one after the end."""
        return [0, *(m.end() for m in re.finditer("\n", self.text))]

    def line_at(self, pos: int) -> int:
        """Return the index of the line containing a position."""
        return bisect_right(self.line_starts(), pos) - 1

    def line_start(self, line: int) -> int:
        """Return the position at which a line starts."""
        starts = self.line_starts()
        return starts[line] if line < len(starts) else len(self.text)

    def line_end(self, line: int) -> int:
        """Return the position of a line's newline character."""
        pos = self.text.find("\n", self.line_start(line))
        return len(self.text) if pos < 0 else pos

    def line_text(self, line: int) -> str:
        """Return the contents of a line, without its newline."""
        return self.text[self.line_start(line) : self.line_end(line)]

    @property
    def last_line(self) -> int:
        """The index of the last line."""
        return self.text.count("\n") - 1

    def line_range(self) -> tuple[int, int]:
        """Return the first and last lines touched by the selection."""
        return self.line_at(self.start), self.line_at(self.end - 1)

    # ------------------------------------------------------------------------ Motions

    @staticmethod
    def width(line: str) -> int:
        """Return the column at which a line ends, accounting for tabs."""
        column = 0
        for ch in line:
            column += TAB_WIDTH - column % TAB_WIDTH if ch == "\t" else 1
        return column

    def index_at(self, line: str, column: int) -> int:
        """Return the index of the character which covers a column."""
        for i in range(len(line)):
            if self.width(line[: i + 1]) > column:
                return i
        return len(line)

    def move_horizontal(self, amount: int) -> None:
        """Move left or right, crossing line boundaries."""
        self.put(self.cursor + amount)

    def move_vertical(self, amount: int) -> None:
        """Move up or down, remembering the desired column."""
        cursor = self.cursor
        line = self.line_at(cursor)
        column = self.width(self.text[self.line_start(line) : cursor])
        if self.goal and self.goal[0] == cursor:
            column = self.goal[1]
        target = max(0, min(line + amount, self.last_line))
        if target == line:
            if self.mode == NORMAL and abs(amount) == 1:
                self.effect("next-cell" if amount > 0 else "previous-cell")
            self.put(cursor)
            return
        self.put(self.line_start(target) + self.index_at(self.line_text(target), column))
        self.goal = (self.cursor, column)

    def word_motion(self, key: str, count: int) -> None:
        """Perform one of the motions ``w``, ``b``, ``e``, ``W``, ``B`` or ``E``."""
        text, size = self.text, len(self.text)
        back = key in "bB"
        long = key.isupper()
        if (back and self.head == 0) or (not back and self.head == size):
            return

        # Start from the character under the cursor
        if self.anchor < self.head:
            anchor, head = (self.head, self.head - 1) if back else (self.head - 1, self.head)
        else:
            anchor, head = (self.head + 1, self.head) if back else (self.head, self.head + 1)

        def reached(prev: str, following: str) -> bool:
            if not is_boundary(prev, following, long):
                return False
            if key in "wW":
                return following == "\n" or not following.isspace()
            return not prev.isspace() or following == "\n"

        for _ in range(count):
            before = anchor, head

            def peek(pos: int) -> str:
                """Return the next character in the direction of travel."""
                index = pos - 1 if back else pos
                return text[index] if 0 <= index < size else ""

            prev = text[head : head + 1] if back else text[max(0, head - 1) : head]
            step = -1 if back else 1
            while peek(head) == "\n":
                prev = "\n"
                head += step
            if prev == "\n":
                anchor = head
            first = head
            while following := peek(head):
                if not prev or reached(prev, following):
                    if head != first:
                        break
                    anchor = head
                prev = following
                head += step
            if (anchor, head) == before:
                break

        if self.mode == SELECT:
            self.put(head - 1 if head > anchor else head, extend=True)
        else:
            self.set(anchor, head)

    def find(self, kind: str, ch: str, count: int) -> None:
        """Extend to a character, as with ``f``, ``t``, ``F`` and ``T``."""
        text, cursor = self.text, self.cursor
        till = kind in "tT"
        pos = cursor
        if kind in "ft":
            pos = cursor + 1
            if till and ch != "\n" and text[pos : pos + 1] == ch:
                count += 1
            pos -= 1
            for _ in range(count):
                pos = text.find(ch, pos + 1)
                if pos < 0:
                    return
            pos -= till
        else:
            if till and cursor and text[cursor - 1] == ch:
                count += 1
            for _ in range(count):
                pos = text.rfind(ch, 0, pos)
                if pos < 0:
                    return
            pos += till
        if self.mode != SELECT:
            self.set(cursor, cursor + 1)
        self.put(pos, extend=True)

    def goto_line(self, line: int) -> None:
        """Move to the start of a line."""
        self.put(self.line_start(max(0, min(line, self.last_line))))

    def first_non_blank(self, line: int) -> int:
        """Return the position of the first non-blank character in a line."""
        content = self.line_text(line)
        return self.line_start(line) + len(content) - len(content.lstrip())

    def blank_lines(self) -> list[bool]:
        """Determine which lines are empty, including the one after the end."""
        return [not line for line in self.text.split("\n")[:-1]] + [False]

    def next_paragraph(self, count: int) -> None:
        """Move to the start of the next paragraph."""
        blank = self.blank_lines()
        cursor = self.cursor
        line = self.line_at(cursor)
        skipping = (
            blank[line]
            and not blank[min(line + 1, len(blank) - 1)]
            and self.line_end(line) == cursor
        )
        line += skipping
        for _ in range(count):
            before = line
            while line < len(blank) and not blank[line]:
                line += 1
            while line < len(blank) and blank[line]:
                line += 1
            if line == before:
                break
        head = self.line_start(line)
        if self.mode == SELECT:
            self.put(head, extend=True)
            self.set(self.anchor, head)
        else:
            self.set(self.head if skipping else cursor, head)

    def previous_paragraph(self, count: int) -> None:
        """Move to the start of the previous paragraph."""
        blank = self.blank_lines()
        cursor = self.cursor
        line = self.line_at(cursor)
        boundary = blank[max(0, line - 1)] and not blank[line]
        at_start = self.line_start(line) == cursor
        line += boundary and not at_start
        for _ in range(count):
            before = line
            while line > 0 and blank[line - 1]:
                line -= 1
            while line > 0 and not blank[line - 1]:
                line -= 1
            if line == before:
                break
        head = self.line_start(line)
        if self.mode == SELECT:
            self.put(head, extend=True)
            self.set(self.anchor, head)
        else:
            self.set(cursor if boundary and at_start else self.head, head)

    # ------------------------------------------------------------- Lines & selections

    def select_line(self, count: int) -> None:
        """Select the current line, or extend to the next if already selected."""
        first, last = self.line_range()
        start = self.line_start(first)
        if (self.start, self.end) == (start, self.line_start(last + 1)):
            last += count
        else:
            last += count - 1
        self.set(start, self.line_start(min(last, self.last_line) + 1))

    def extend_to_lines(self) -> None:
        """Grow the selection to cover whole lines."""
        first, last = self.line_range()
        start, end = self.line_start(first), self.line_start(last + 1)
        self.set(*((start, end) if self.anchor < self.head else (end, start)))

    def shrink_to_lines(self) -> None:
        """Shrink the selection to the whole lines inside it."""
        first, last = self.line_range()
        if first == last:
            return
        start, end = self.line_start(first), self.line_start(last + 1)
        if start != self.start:
            start = self.line_start(first + 1)
        if end != self.end:
            end = self.line_start(last)
        if start < end:
            self.set(*((start, end) if self.anchor < self.head else (end, start)))

    def trim(self) -> None:
        """Remove whitespace from the ends of the selection."""
        content = self.selected
        if not content.strip():
            self.put(self.cursor, extend=False)
            return
        start = self.start + len(content) - len(content.lstrip())
        end = self.start + len(content.rstrip())
        self.set(*((start, end) if self.anchor < self.head else (end, start)))

    # ----------------------------------------------------------------- Pairs & objects

    def enclosing(self, opener: str, closer: str, pos: int) -> tuple[int, int] | None:
        """Find the nearest pair of brackets around (or at) a position."""
        text = self.text
        regions = code_regions(text) if self.is_code else []
        inside = next((r for r in regions if r[0] <= pos < r[1]), None)
        attempts: list[tuple[int, int, list[tuple[int, int, str]]]] = []
        if inside:
            # Prefer a pair in the same string, then look outside it
            attempts.append((inside[0], inside[1], []))
        attempts.append((0, len(text), regions))

        for low, high, ignored in attempts:
            hidden = {i for s, e, _ in ignored for i in range(s, e)}
            depth = 0
            begin = -1
            for i in range(pos, low - 1, -1):
                if i in hidden:
                    continue
                if text[i] == closer and i != pos:
                    depth += 1
                elif text[i] == opener:
                    if depth == 0:
                        begin = i
                        break
                    depth -= 1
            if begin < 0:
                continue
            depth = 0
            for i in range(begin + 1, high):
                if i in hidden:
                    continue
                if text[i] == opener:
                    depth += 1
                elif text[i] == closer:
                    if depth == 0:
                        return begin, i
                    depth -= 1
        return None

    def quoted(self, quote: str, pos: int) -> tuple[int, int] | None:
        """Find the nearest pair of quotes around a position."""
        text = self.text
        if text[pos] == quote:
            # It is ambiguous which side we are on, unless we know what is a string
            for start, end, kind in code_regions(text):
                if kind == "string" and start <= pos < end and text[end - 1] == quote:
                    opening = text.find(quote, start)
                    if pos in (opening, end - 1):
                        return opening, end - 1
            return None
        start, end = text.rfind(quote, 0, pos), text.find(quote, pos)
        return None if start < 0 or end < 0 else (start, end)

    def find_pair(self, ch: str, count: int = 1) -> tuple[int, int] | None:
        """Find a surrounding pair, where ``m`` means the closest one."""
        pos = self.cursor
        if ch == "m":
            found = [
                pair
                for opener, closer in OPENERS.items()
                if opener != "<" and (pair := self.enclosing(opener, closer, pos))
            ]
            if self.is_code:
                for start, end, kind in code_regions(self.text):
                    if kind == "string" and start <= pos < end:
                        quote = self.text[end - 1]
                        if quote in QUOTES and (opening := self.text.find(quote, start)) < end - 1:
                            found.append((opening, end - 1))
            return max(found, default=None)
        opener, closer = pair_for(ch)
        if opener == closer:
            return self.quoted(ch, pos)
        pair = None
        for _ in range(count):
            pair = self.enclosing(opener, closer, pos)
            if pair is None:
                return None
            pos = pair[0] - 1
            if pos < 0:
                break
        return pair

    def match_bracket(self) -> None:
        """Move to the matching bracket."""
        pos = self.cursor
        ch = self.text[pos]
        if ch in "()[]{}" and (pair := self.enclosing(*pair_for(ch), pos)):
            self.put(pair[1] if pos == pair[0] else pair[0])
        elif ch in QUOTES and (pair := self.quoted(ch, pos)):
            self.put(pair[1] if pos == pair[0] else pair[0])
        elif pair := self.find_pair("m"):
            self.put(pair[1])

    def text_object(self, around: bool, ch: str, count: int) -> None:
        """Select inside or around an object."""
        if ch in "wW":
            self.word_object(around, ch == "W")
        elif ch == "p":
            self.paragraph_object(around, count)
        elif ch == "m" or not (ch.isalnum() or ch.isspace()):
            if pair := self.find_pair(ch, count):
                start, end = pair[0] + (not around), pair[1] + around
                if start == end:
                    # There is nothing inside the pair
                    self.set(start, end)
                else:
                    self.set(*((start, end) if self.anchor < self.head else (end, start)))
        else:
            self.effect("message", f"text object '{ch}' is not supported")

    def word_object(self, around: bool, long: bool) -> None:
        """Select a word."""
        text, size, pos = self.text, len(self.text), self.cursor

        def boundary(pos: int, step: int) -> int:
            if step > 0:
                prev = "space" if pos == 0 else category(text[pos - 1])
            else:
                prev = "space" if pos == size else category(text[pos])
            while 0 <= (index := pos if step > 0 else pos - 1) < size:
                current = category(text[index])
                if current in ("eol", "space"):
                    break
                if not long and current != prev and pos not in (0, size):
                    break
                pos += step
                prev = current
            return pos

        start = boundary(pos, -1)
        end = pos if category(text[pos]) in ("eol", "space") else boundary(pos + 1, 1)
        if around and start != end:

            def blank(i: int) -> bool:
                return 0 <= i < size and category(text[i]) == "space"

            if blank(end):
                while blank(end):
                    end += 1
            else:
                while blank(start - 1):
                    start -= 1
        self.set(start, end)

    def paragraph_object(self, around: bool, count: int) -> None:
        """Select a paragraph."""
        blank = self.blank_lines()
        cursor = self.cursor
        line = self.line_at(cursor)
        at_end = self.line_end(line) == cursor
        prev_boundary = blank[max(0, line - 1)] and not blank[line]
        # Being on the first blank line of a gap selects the paragraph below it
        next_boundary = blank[line] and not blank[max(0, line - 1)]

        def backwards(line: int) -> int:
            while line > 0 and blank[line - 1]:
                line -= 1
            while line > 0 and not blank[line - 1]:
                line -= 1
            return line

        first = line + (prev_boundary or next_boundary)
        if not (next_boundary and at_end):
            first = backwards(first)
        line += next_boundary and at_end
        done = 0
        for _ in range(count):
            moved = False
            while line < len(blank) and not blank[line]:
                line += 1
                moved = True
            while line < len(blank) and blank[line]:
                line += 1
            done += moved
        if done != count and line >= len(blank):
            first = backwards(first)
        if not around:
            while line > 0 and line <= len(blank) and blank[line - 1]:
                line -= 1
        self.set(self.line_start(first), self.line_start(line))

    def surround_add(self, ch: str) -> None:
        """Surround the selection with a pair."""
        opener, closer = ("\n", "\n") if ch == "ret" else pair_for(ch)
        start, end = self.start, self.end
        forward = self.anchor < self.head
        self.text = self.text[:start] + opener + self.selected + closer + self.text[end:]
        if not self.text.endswith("\n"):
            self.text += "\n"
        end += len(opener) + len(closer)
        self.set(*((start, end) if forward else (end, start)))
        self.mode = NORMAL

    def surround_change(self, ch: str, new: str | None, count: int) -> None:
        """Replace or delete a surrounding pair."""
        if not (pair := self.find_pair(ch, count)):
            self.effect("message", "surround pair not found")
            return
        opener, closer = pair_for(new) if new else ("", "")
        start, end = pair
        self.change([(start, start + 1, opener), (end, end + 1, closer)])
        self.mode = NORMAL

    # ------------------------------------------------------------------------ Changes

    def yank(self) -> None:
        """Copy the selection to the active register."""
        self.write_register(self.selected)

    def write_register(self, value: str) -> None:
        """Store text in the active register."""
        name = self.register or '"'
        if name in "+*":
            self.effect("copy", value)
        elif name != "_":
            self.registers[name] = value

    def read_register(self) -> str | None:
        """Get text from the active register, or None if the host has to supply it."""
        return self.registers.get(self.register or '"', "")

    def delete_selection(self) -> None:
        """Delete the selection, staying in the text when the last line is removed."""
        removes_end = self.end == len(self.text) and self.text[self.end - 1] == "\n"
        whole_lines = self.line_start(self.line_at(self.start)) == self.start
        start = self.start
        if removes_end and whole_lines and start > 0:
            # The last lines are going: the previous line becomes the last one
            self.text = self.text[:start]
            pos = self.line_start(self.last_line)
            self.set(pos, pos + 1)
        else:
            self.replace(start, self.end, "")
            self.set(start, start + 1)

    def paste(self, value: str, after: bool, count: int) -> None:
        """Paste text before or after the selection, and select it."""
        if not value:
            return
        first, last = self.line_range()
        if value.endswith("\n"):
            pos = self.line_start(last + 1) if after else self.line_start(first)
        else:
            pos = self.end if after else self.start
        value *= count
        forward = self.anchor < self.head
        if self.mode == NORMAL:
            self.text = self.text[:pos] + value + self.text[pos:]
            if not self.text.endswith("\n"):
                self.text += "\n"
            end = pos + len(value)
            self.set(*((pos, end) if forward else (end, pos)))
        else:
            self.change([(pos, pos, value)])
        self.mode = NORMAL

    def substitute(self, new: str) -> None:
        """Replace the selected text, and select the replacement."""
        start, forward = self.start, self.anchor < self.head
        self.replace(start, self.end, new)
        end = start + len(new)
        self.set(*((start, end) if forward else (end, start)))
        self.mode = NORMAL

    def indent(self, count: int) -> None:
        """Indent the selected lines."""
        first, last = self.line_range()
        self.change(
            [
                (self.line_start(i), self.line_start(i), INDENT * count)
                for i in range(first, last + 1)
                if self.line_text(i).strip()
            ]
        )
        self.mode = NORMAL

    def unindent(self, count: int) -> None:
        """Unindent the selected lines."""
        first, last = self.line_range()
        edits = []
        for i in range(first, last + 1):
            line, start = self.line_text(i), self.line_start(i)
            width = size = 0
            while size < len(line) and line[size] in " \t" and width < len(INDENT) * count:
                width += 1 if line[size] == " " else len(INDENT)
                size += 1
            if size:
                edits.append((start, start + size, ""))
        self.change(edits)
        self.mode = NORMAL

    def join(self) -> None:
        """Join the selected lines."""
        first, last = self.line_range()
        if first == last:
            last += 1
        last = min(last, self.last_line)
        edits = []
        commented = self.is_code and self.line_text(first).lstrip().startswith("#")
        for i in range(first, last):
            line = self.line_text(i + 1)
            skip = len(line) - len(line.lstrip())
            if commented and line.lstrip().startswith("#"):
                rest = line.lstrip()[1:]
                skip = len(line) - len(rest.lstrip())
            separator = " " if skip < len(line) else ""
            edits.append((self.line_end(i), self.line_start(i + 1) + skip, separator))
        self.change(edits)

    def toggle_comment(self) -> None:
        """Comment or uncomment the selected lines."""
        first, last = self.line_range()
        lines = [i for i in range(first, last + 1) if self.line_text(i).strip()]
        if not lines:
            return
        edits = []
        if all(self.line_text(i).lstrip().startswith("#") for i in lines):
            for i in lines:
                start = self.first_non_blank(i)
                size = 2 if self.text[start + 1] == " " else 1
                edits.append((start, start + size, ""))
        else:
            column = min(self.first_non_blank(i) - self.line_start(i) for i in lines)
            for i in lines:
                pos = self.line_start(i) + column
                edits.append((pos, pos, "# "))
        self.change(edits)
        self.mode = NORMAL

    def increment(self, amount: int) -> None:
        """Add to the number under the cursor."""
        saved = self.anchor, self.head
        if self.end - self.start == 1:
            line = self.line_at(self.cursor)
            start = self.line_start(line)
            for match in re.finditer(r"(?<![\w.])-?\d+(?![\w.])", self.line_text(line)):
                if match.start() <= self.cursor - start < match.end():
                    self.set(start + match.start(), start + match.end())
                    break
        if re.fullmatch(r"-?\d+", self.selected):
            old = self.selected
            digits = old.lstrip("-")
            value = int(old) + amount
            width = len(digits) if digits.startswith("0") and len(digits) > 1 else 0
            self.substitute(("-" if value < 0 else "") + str(abs(value)).zfill(width))
        else:
            self.set(*saved)

    def add_line(self, below: bool, count: int) -> None:
        """Add empty lines without entering insert mode."""
        first, last = self.line_range()
        pos = self.line_start(last + 1) if below else self.line_start(first)
        if pos == len(self.text):
            # Keep the final newline final
            anchor, head = self.anchor, self.head
            self.text += "\n" * count
            self.set(anchor, head)
        else:
            self.change([(pos, pos, "\n" * count)])

    # -------------------------------------------------------------------- Insert mode

    def start_insert(self, key: str) -> None:
        """Enter insert mode using one of ``i a I A o O c``."""
        keep = None
        if key == "i":
            pos, keep = self.start, (self.start, self.end)
        elif key == "a":
            pos, keep = self.end, (self.start, self.end)
            if self.source == "":
                pos = 0
            elif pos == len(self.text):
                self.text += "\n"
        elif key == "I":
            pos = self.first_non_blank(self.line_at(self.cursor))
        elif key == "A":
            pos = self.line_end(self.line_at(self.cursor))
        elif key in "oO":
            pos = self.open_line(below=key == "o")
        else:  # c
            first, last = self.line_range()
            start = self.start
            if (start, self.end) == (self.line_start(first), self.line_start(last + 1)):
                # Changing whole lines leaves one line, with the same indentation
                indent = self.text[start : self.first_non_blank(first)]
                self.replace(start, self.end, indent + "\n")
                pos = start + len(indent)
            else:
                self.replace(start, self.end, "")
                pos = start
        self.insertion = Insertion(key, pos, self.text, keep)
        self.mode = INSERT
        self.set(pos, pos + 1)

    def open_line(self, below: bool) -> int:
        """Add an indented line, returning the position to insert at."""
        first, last = self.line_range()
        line = self.line_text(last if below else first)
        indent = line[: len(line) - len(line.lstrip())]
        if self.is_code and line.lstrip().startswith("#"):
            # Continue the comment
            indent += "# "
        if below:
            code = re.sub(r"\s+#.*$", "", line).rstrip() if self.is_code else ""
            if code.endswith((":", "(", "[", "{")):
                indent += INDENT
            pos = self.line_end(last)
            self.text = self.text[:pos] + "\n" + indent + self.text[pos:]
            return pos + 1 + len(indent)
        pos = self.line_start(first)
        self.text = self.text[:pos] + indent + "\n" + self.text[pos:]
        return pos + len(indent)

    def finish_insert(self, source: str, cursor: int) -> None:
        """Leave insert mode, given the text and cursor after typing."""
        self.text = source + "\n"
        self.mode = NORMAL
        entry, self.insertion = self.insertion, None
        if entry is None:
            self.set(cursor, cursor + 1)
            return
        before, after = entry.text[: entry.pos], entry.text[entry.pos :]
        size = len(self.text) - len(before) - len(after)
        intact = size >= 0 and self.text.startswith(before) and self.text.endswith(after)
        if intact:
            self.last_insert = entry.key, self.text[entry.pos : entry.pos + size]
        if entry.keep and intact and cursor == entry.pos + size:
            start, end = entry.keep
            if entry.key == "i":
                self.set(end + size, cursor)
                return
            if cursor > start:
                self.set(start, cursor)
                return
        if entry.key == "a" and cursor > self.line_start(self.line_at(cursor)):
            cursor -= 1
        self.set(cursor, cursor + 1)

    def repeat_insert(self) -> None:
        """Repeat the last insertion."""
        if not self.last_insert:
            return
        key, typed = self.last_insert
        self.start_insert(key)
        pos = self.insertion.pos if self.insertion else self.cursor
        text = self.text[:pos] + typed + self.text[pos:]
        self.finish_insert(text[:-1], pos + len(typed))

    # ----------------------------------------------------------------------- Dispatch

    def handle(self, key: str) -> None:
        """Process a key in normal or select mode.

        Args:
            key: A character, or the name of a key such as ``"left"``, ``"A-d"``,
                ``"esc"`` or ``"ret"``

        """
        if key == "esc":
            if self.waiting:
                self.cancel()
            else:
                self.mode = NORMAL
            return
        if not self.pending and (key in "123456789" or (key == "0" and self.count_str)):
            self.count_str = (self.count_str + key)[:6]
            return

        sequence = self.pending + key
        if self.pending == '"':
            self.pending = ""
            self.register = key if len(key) == 1 else None
            return
        if sequence in PREFIXES or (len(sequence) == 3 and sequence.startswith("mr")):
            self.pending = sequence
            if len(sequence) == 3 and not self.find_pair(key, int(self.count_str or 1)):
                self.cancel()
                self.effect("message", "surround pair not found")
            return

        has_count = bool(self.count_str)
        count = int(self.count_str or 1)
        prefix, self.pending, self.count_str = self.pending, "", ""
        goal = self.goal
        if prefix:
            self.prefixed(prefix, key, count, has_count)
        else:
            self.simple(key, count, has_count)
        if self.goal is goal:
            self.goal = None
        self.register = None

    def prefixed(self, prefix: str, key: str, count: int, has_count: bool) -> None:
        """Process the last key of a sequence."""
        char = {"ret": "\n", "tab": "\t"}.get(key, key)
        if prefix in ("f", "t", "F", "T"):
            if len(char) == 1:
                self.repeatable(prefix, char, count)
        elif prefix == "r":
            if len(char) == 1:
                # The newline which ends the text is not really there to be replaced
                kept = "\n" if self.end == len(self.text) else ""
                size = self.end - self.start - len(kept)
                self.substitute(char * size + kept)
        elif prefix == "g":
            self.goto(key, count, has_count)
        elif prefix == "m":
            if key == "m":
                self.match_bracket()
        elif prefix in ("mi", "ma"):
            if len(key) == 1:
                self.repeatable(prefix, key, count)
        elif prefix == "ms":
            if len(key) == 1 or key == "ret":
                self.surround_add(key)
        elif prefix == "md":
            if len(key) == 1:
                self.surround_change(key, None, count)
        elif prefix.startswith("mr"):
            if len(key) == 1:
                self.surround_change(prefix[2], key, count)
        elif prefix in "[]":
            if key == "p":
                self.repeatable(prefix, key, count)
            elif key == " ":
                self.add_line(prefix == "]", count)
        elif prefix == " ":
            self.space(key, count)

    def repeatable(self, kind: str, char: str, count: int) -> None:
        """Perform a motion which can be repeated with ``A-.``."""
        self.last_motion = kind, char, count
        if kind in ("mi", "ma"):
            self.text_object(kind == "ma", char, count)
        elif kind == "]":
            self.next_paragraph(count)
        elif kind == "[":
            self.previous_paragraph(count)
        else:
            self.find(kind, char, count)

    def goto(self, key: str, count: int, has_count: bool) -> None:
        """Process a key following ``g``."""
        line = self.line_at(self.cursor)
        if key == "g":
            self.goto_line(count - 1 if has_count else 0)
        elif key == "e":
            self.goto_line(self.last_line)
        elif key == "h":
            self.put(self.line_start(line))
        elif key == "l":
            self.put(max(self.line_start(line), self.line_end(line) - 1))
        elif key == "s":
            self.put(self.first_non_blank(line))
        elif key == "|":
            self.put(min(self.line_start(line) + count - 1, self.line_end(line)))
        elif key in "jk":
            self.move_vertical(count if key == "j" else -count)
        elif key == "n":
            self.effect("next-tab")
        elif key == "p":
            self.effect("previous-tab")

    def space(self, key: str, count: int) -> None:
        """Process a key following the space bar."""
        if key == "y":
            self.effect("copy", self.selected)
            self.mode = NORMAL
        elif key in "pPR":
            self.effect("paste-" + {"p": "after", "P": "before", "R": "replace"}[key], count)
        elif key == "c":
            self.toggle_comment()
        elif key == "k":
            self.effect("docs")
        elif key == "m":
            self.effect("menu")
        elif key == "x":
            self.effect("external-editor")
        elif key == "?":
            self.effect("palette")

    def simple(self, key: str, count: int, has_count: bool) -> None:
        """Process a key which is not part of a sequence."""
        if key in ("h", "left", "backspace"):
            self.move_horizontal(-count)
        elif key in ("l", "right"):
            self.move_horizontal(count)
        elif key in ("j", "down"):
            self.move_vertical(count)
        elif key in ("k", "up"):
            self.move_vertical(-count)
        elif key in ("w", "b", "e", "W", "B", "E"):
            self.word_motion(key, count)
        elif key == "home":
            self.goto("h", 1, False)
        elif key == "end":
            self.goto("l", 1, False)
        elif key == "G":
            if has_count:
                self.goto_line(count - 1)
        elif key == "A-.":
            if self.last_motion:
                for _ in range(count):
                    self.repeatable(*self.last_motion)
        elif key == "v":
            self.mode = NORMAL if self.mode == SELECT else SELECT
        elif key in ("i", "a", "I", "A", "o", "O"):
            self.start_insert(key)
        elif key in ("c", "A-c"):
            if key == "c":
                self.yank()
            self.start_insert("c")
        elif key in ("d", "A-d"):
            if key == "d":
                self.yank()
            self.delete_selection()
            self.mode = NORMAL
        elif key == "y":
            self.yank()
            self.mode = NORMAL
        elif key in ("p", "P", "R"):
            if self.register and self.register in "+*":
                self.space(key, count)
            elif value := self.read_register():
                if key == "R":
                    self.substitute(value * count)
                else:
                    self.paste(value, key == "p", count)
        elif key == "x":
            self.select_line(count)
        elif key == "X":
            self.extend_to_lines()
        elif key == "A-x":
            self.shrink_to_lines()
        elif key == "%":
            self.set(0, len(self.text))
        elif key == ";":
            self.put(self.cursor, extend=False)
        elif key == "A-;":
            self.anchor, self.head = self.head, self.anchor
        elif key == "A-:":
            self.anchor, self.head = self.start, self.end
        elif key == "_":
            self.trim()
        elif key == "~":
            self.substitute(self.selected.swapcase())
        elif key == "`":
            self.substitute(self.selected.lower())
        elif key == "A-`":
            self.substitute(self.selected.upper())
        elif key == ">":
            self.indent(count)
        elif key == "<":
            self.unindent(count)
        elif key == "J":
            self.join()
        elif key == "=":
            self.effect("format")
        elif key == "c-c":
            self.toggle_comment()
        elif key == "c-a":
            self.increment(count)
        elif key == "c-x":
            self.increment(-count)
        elif key == ".":
            for _ in range(count):
                self.repeat_insert()
        elif key == "u":
            self.effect("undo", count)
            self.mode = NORMAL
        elif key == "U":
            self.effect("redo", count)
            self.mode = NORMAL
        elif key in ("/", "?"):
            self.effect("search", key == "/")
        elif key == "n":
            self.effect("search-next", count)
        elif key == "N":
            self.effect("search-previous", count)
        elif key == "*":
            self.effect("search-selection", self.selected.rstrip("\n"))
        elif key == ":":
            self.effect("command")
        elif key in ("c-d", "pagedown"):
            self.effect("scroll", (1, key == "pagedown"))
        elif key in ("c-u", "pageup"):
            self.effect("scroll", (-1, key == "pageup"))
        elif key == "c-w":
            self.effect("message", "use :bc to close a file")
        elif key in UNSUPPORTED:
            self.effect("message", f"{key}: {UNSUPPORTED[key]}")


def type_keys(editor: Editor, keys: list[str]) -> None:
    """Feed keys to an editor, including those typed in insert mode.

    This provides just enough of an insert mode to test the engine on its own.
    """
    for key in keys:
        if editor.mode != INSERT:
            editor.handle(key)
        elif key == "esc":
            editor.finish_insert(editor.source, editor.cursor)
        else:
            char = {"ret": "\n"}.get(key, key)
            pos = editor.cursor
            editor.text = editor.text[:pos] + char + editor.text[pos:]
            editor.set(pos + 1, pos + 2)
