"""Compare the engine with the real Helix, using random key sequences.

Usage: uv run python tests/fuzz_against_helix.py [CASES] [SEED]
"""

from __future__ import annotations

import random
import re
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from helix_driver import run_hx

from hxnb.engine import Editor, type_keys

TEXTS = [
    "import torch\n\n\nclass Net(nn.Module):\n    def forward(self, x):\n        return self.fc(x[0], y=[1, 2])\n\n    # done\n",
    "foo.bar_baz(a, b)  +  qux\n\nx = {'k': (1, 2), \"s\": [3]}\nlast line here\n",
    "a\n\n\nb c  d\n    indented word\n\tTabbed\nend\n",
    "año = niño + 10\nprint(año, 'ñandú')\n",
    "one two\n",
]
MOTIONS = [
    ["w"], ["b"], ["e"], ["W"], ["B"], ["E"], ["h"], ["l"], ["j"], ["k"],
    ["g", "g"], ["g", "e"], ["g", "h"], ["g", "l"], ["g", "s"], ["3", "G"],
    ["2", "w"], ["3", "b"], ["2", "e"], ["2", "j"], ["4", "l"], ["2", "W"],
    ["f", "a"], ["t", "a"], ["F", "a"], ["T", "a"], ["f", " "], ["t", "("], ["F", "e"],
    ["2", "f", "e"], ["2", "t", "a"], ["f", "ret"], ["A-."],
    ["]", "p"], ["[", "p"], ["2", "]", "p"],
]  # fmt: skip
SELECTIONS = [
    ["v"], ["x"], ["2", "x"], ["X"], ["A-x"], ["%"], [";"], ["A-;"], ["A-:"], ["_"],
    ["m", "i", "w"], ["m", "a", "w"], ["m", "i", "W"], ["m", "a", "W"],
    ["m", "i", "p"], ["m", "a", "p"], ["esc"],
]  # fmt: skip
PAIRS = [
    ["m", "i", "("], ["m", "a", "("], ["m", "i", "["], ["m", "a", "{"], ["m", "m"],
    ["m", "s", "("], ["m", "s", '"'], ["m", "d", "("], ["m", "r", "(", "["],
    ["m", "i", "'"], ["m", "a", '"'],
]  # fmt: skip
EDITS = [
    ["d"], ["y"], ["p"], ["P"], ["R"], ["A-d"], ["r", "z"], ["~"], ["`"], ["A-`"],
    [">"], ["<"], ["J"], ["c", "N", "w", "esc"], ["i", "X", "Y", "esc"],
    ["a", "X", "Y", "esc"], ["I", "Z", "esc"], ["A", "Z", "esc"], ["."],
    ["o", "n", "esc"], ["O", "n", "esc"], ["2", "p"], ["]", " "], ["[", " "],
    ["c-c"], ["c-a"], ["c-x"], ['"', "a", "y"], ['"', "a", "p"], ["2", ">"],
]  # fmt: skip
GROUPS = {"motions": MOTIONS, "selections": SELECTIONS, "pairs": PAIRS, "edits": EDITS}

SHOW_RANGE = ["esc", "i", "«", "esc", "a", "»", "esc"]
SHOW_CURSOR = ["esc", ";", "i", "¦", "esc"]


def flatten(steps: list[list[str]]) -> list[str]:
    """Join steps into one list of keys, splitting typed text into characters."""
    return [key for step in steps for key in step]


class Phantom(Exception):
    """Raised when Helix would move to the empty line after the final newline.

    A notebook cell has no such line, so differing from Helix here is deliberate.
    """


class StrictEditor(Editor):
    """An editor which refuses to compare cases that depend on the phantom line."""

    def move_vertical(self, amount: int) -> None:
        """Move vertically, unless this would leave the text."""
        if self.line_at(self.cursor) + amount > self.last_line:
            raise Phantom
        super().move_vertical(amount)

    def delete_selection(self) -> None:
        """Delete, unless this would remove the final newline."""
        if self.end == len(self.text):
            raise Phantom
        super().delete_selection()

    def word_motion(self, key: str, count: int) -> None:
        """Move by words, unless a further step could leave the text."""
        super().word_motion(key, count)
        if self.cursor == len(self.text) - 1:
            raise Phantom

    def start_insert(self, key: str) -> None:
        """Enter insert mode, unless Helix would guess an indent for an empty line."""
        if key in "IA" and not self.line_text(self.line_at(self.cursor)).strip():
            raise Phantom
        super().start_insert(key)

    def handle(self, key: str) -> None:
        """Handle a key, unless it could move past the final newline."""
        moves = key in ("w", "W", "e", "E", "l", "ret", "p", "right")
        if self.cursor == len(self.text) - 1 and moves:
            raise Phantom
        super().handle(key)


def run_engine(text: str, keys: list[str]) -> str:
    """Run keys through the engine, with a minimal undo."""
    editor = StrictEditor(is_code=True)
    editor.load(text[:-1], 0, 1)
    history: list[tuple[str, int, int]] = []
    for key in keys:
        before = (editor.source, editor.anchor, editor.head)
        was_inserting = editor.mode == "INS"
        type_keys(editor, [key])
        if editor.source != before[0] or (editor.mode == "INS" and not was_inserting):
            if not was_inserting:
                history.append(before)
        for name, _ in editor.effects:
            if name == "undo":
                while history:
                    state = history.pop()
                    if state[0] != editor.source:
                        editor.load(*state)
                        break
        editor.effects.clear()
    return editor.text


def compare(case: tuple[str, list[list[str]]]) -> list[tuple]:
    """Return the differences between Helix and the engine for a case."""
    text, steps = case
    failures = []
    for show in (SHOW_RANGE, SHOW_CURSOR):
        keys = flatten(steps) + show
        try:
            actual = run_engine(text, keys)
        except Phantom:
            return []
        expected = run_hx(text, keys)
        if any(step[0] in "oO" for step in steps):
            # Helix indents new lines using tree-sitter, so only compare the content
            expected, actual = (re.sub(r"(?m)^[ «¦]+", "", x) for x in (expected, actual))
        if expected != actual:
            failures.append((text, steps, expected, actual))
    return failures


def main() -> None:
    """Run the fuzzer."""
    cases = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    rng = random.Random(int(sys.argv[2]) if len(sys.argv) > 2 else 0)
    names = sys.argv[3].split(",") if len(sys.argv) > 3 else list(GROUPS)
    size = int(sys.argv[4]) if len(sys.argv) > 4 else 5
    pool = []
    for _ in range(cases):
        steps = [rng.choice(MOTIONS) for _ in range(rng.randint(0, 2))]
        steps += [rng.choice(GROUPS[rng.choice(names)]) for _ in range(rng.randint(1, size))]
        pool.append((rng.choice(TEXTS), steps))
    with ThreadPoolExecutor(12) as executor:
        results = [failure for failures in executor.map(compare, pool) for failure in failures]
    results.sort(key=lambda x: len(x[1]))
    last = Counter(" ".join(steps[-1]) for _, steps, *_ in results)
    for text, steps, expected, actual in results[:14]:
        print("TEXT  ", repr(text), "\nKEYS  ", "  ".join(" ".join(s) for s in steps))
        print("HELIX ", repr(expected), "\nHXNB  ", repr(actual), "\n")
    print(f"{len(results)} differences in {cases} cases; final keys: {last.most_common(12)}")


if __name__ == "__main__":
    main()
