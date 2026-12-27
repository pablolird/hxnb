"""Test the whole application, by running it in tmux."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(not shutil.which("tmux"), reason="tmux is not installed")
CODE = "import os\nfoo = bar(1, 2)\nprint('hi')"


class Terminal:
    """Runs hxnb in a terminal, with its own home folder."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.name = "hxnb-" + uuid.uuid4().hex[:8]

    def tmux(self, *args: str) -> str:
        command = ["tmux", "-L", self.name, "-f", "/dev/null", *args]
        return subprocess.run(command, capture_output=True, text=True).stdout

    def start(self, *files: str, args: str = "", ready: str = "▌Cell ") -> None:
        home = self.tmp / "home"
        home.mkdir(exist_ok=True)
        path = f"{Path(sys.executable).parent}:{os.environ['PATH']}"
        self.tmux(
            "new-session", "-d", "-x", "100", "-y", "34", "-c", str(self.tmp),
            f"env HOME={home} PATH='{path}' {sys.executable} -m hxnb --clipboard internal "
            f"--log-file {self.tmp}/log.txt --log-level error {args} {' '.join(files)} 2>{self.tmp}/err.txt",
        )  # fmt: skip
        self.wait(ready, timeout=30)
        time.sleep(0.3)

    def keys(self, *keys: str) -> None:
        for key in keys:
            literal = ["-l"] if len(key) == 1 else []
            # tmux treats a final semicolon as a separator
            self.tmux("send-keys", *literal, "\\;" if key == ";" else key)
            time.sleep(0.06)

    def screen(self) -> str:
        return self.tmux("capture-pane", "-p")

    def wait(self, text: str, timeout: float = 8, gone: bool = False) -> str:
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            if (text in (screen := self.screen())) is not gone:
                return screen
            time.sleep(0.08)
        errors = "".join(p.read_text()[-1500:] for p in self.tmp.glob("*.txt"))
        raise AssertionError(f"waiting for {text!r} (gone={gone}):\n{self.screen()}\n{errors}")

    def save(self, name: str = "one.ipynb") -> list[str]:
        """Save the notebook and return the source of its cells."""
        path = self.tmp / name
        before = path.stat().st_mtime_ns
        self.keys("C-s")
        end = time.monotonic() + 8
        while path.stat().st_mtime_ns == before:
            assert time.monotonic() < end, "not saved:\n" + self.screen()
            time.sleep(0.05)
        while True:
            try:
                cells = json.loads(path.read_text())["cells"]
            except json.JSONDecodeError:
                # The file is still being written
                assert time.monotonic() < end
                time.sleep(0.05)
            else:
                return ["".join(cell["source"]) for cell in cells]


def notebook(path: Path, *cells: str) -> None:
    code = {"cell_type": "code", "metadata": {}, "outputs": [], "execution_count": None}
    spec = {"display_name": "Python 3", "language": "python", "name": "python3"}
    data = {
        "cells": [{**code, "id": f"c{i}", "source": s} for i, s in enumerate(cells)],
        "metadata": {"kernelspec": spec},
        "nbformat": 4,
        "nbformat_minor": 5,
    }
    path.write_text(json.dumps(data))


@pytest.fixture
def term(tmp_path: Path):
    notebook(tmp_path / "one.ipynb", CODE, "1 + 41")
    notebook(tmp_path / "two.ipynb", "second = 2")
    terminal = Terminal(tmp_path)
    yield terminal
    terminal.tmux("kill-server")
    log = tmp_path / "log.txt"
    assert "Traceback" not in (log.read_text() if log.exists() else ""), log.read_text()


def test_edit_and_undo(term: Terminal) -> None:
    term.start("one.ipynb")
    term.wait("CELL")
    term.keys("Enter")
    term.wait("NOR")
    term.keys("x", "d")
    assert term.save()[0] == "foo = bar(1, 2)\nprint('hi')"
    term.keys("u")
    assert term.save()[0] == CODE
    term.keys("U")
    assert term.save()[0] == "foo = bar(1, 2)\nprint('hi')"
    # An insertion is a single step, whatever is typed
    term.keys("u", "g", "g", "o")
    term.wait("INS")
    term.keys("a", "Space", "=", "Space", "1", "Enter", "b", "BSpace", "c", "Escape")
    term.wait("NOR")
    assert term.save()[0] == CODE.replace("os\n", "os\na = 1\nc\n")
    term.keys("u")
    assert term.save()[0] == CODE
    term.keys("U")
    assert term.save()[0] == CODE.replace("os\n", "os\na = 1\nc\n")


def test_redo_is_lost_after_a_change(term: Terminal) -> None:
    term.start("one.ipynb")
    term.keys("Enter", "x", "d", "u", "x", "r", "z", "U")
    term.wait("newest change")
    assert term.save()[0].startswith("zzzzzzzzzz")
    term.keys("u", "u", "i", "Q", "Escape", "U")
    # The cursor returns to where it was before the change: the end of the line
    assert term.save()[0].startswith("import osQ\n")


def test_change_inside_brackets_and_repeat(term: Terminal) -> None:
    term.start("one.ipynb")
    term.keys("Enter", "j", "f", "1", "m", "i", "(", "c", "z", "Escape")
    assert term.save()[0] == CODE.replace("1, 2", "z")
    term.keys("j", "g", "h", "w", "l", "l", "m", "i", "(", "c", "ñ", "Escape")
    assert term.save()[0].endswith("print(ñ)")


def test_yank_between_cells(term: Terminal) -> None:
    term.start("one.ipynb")
    # "j" on the last line moves to the next cell
    term.keys("Enter", "x", "y", "g", "e", "j")
    term.wait("Cell 2")
    term.wait("NOR")
    term.keys("p")
    assert term.save() == [CODE, "1 + 41\nimport os"]
    term.keys("k", "k")
    term.wait("Cell 1")


def test_switch_files_only_outside_of_cells(term: Terminal) -> None:
    term.start("one.ipynb", "two.ipynb")
    term.wait("second = 2")
    term.keys("K")
    term.wait("import os")
    term.keys("J")
    term.wait("second = 2")
    term.keys("J")
    term.wait("import os")
    term.wait("▌Cell ")
    # In a cell, "J" joins lines, and is just a letter in insert mode
    term.keys("Enter", "J")
    assert term.save()[0].startswith("import os foo = bar")
    term.keys("u", "i", "J", "K", "Escape")
    assert term.save()[0] == "JK" + CODE
    # "gn" switches files while editing
    term.keys("g", "n")
    term.wait("second = 2")


def test_menus(term: Terminal) -> None:
    term.start("one.ipynb")
    for letter, item in (("f", "Open File"), ("k", "Restart kernel"), ("r", "Run all cells")):
        term.keys("Space", letter)
        term.wait(item)
        term.keys("Escape")
        term.wait(item, gone=True)
    # The menu does not switch files or edit the notebook, and focus returns
    term.keys("Enter")
    term.wait("NOR")
    term.keys("Space", "m")
    term.wait("Open File")
    term.keys("Escape")
    term.wait("NOR")
    term.keys("x", "d")
    assert term.save()[0].startswith("foo")


def test_run_from_each_mode(term: Terminal) -> None:
    term.start("one.ipynb")
    term.keys("j", "C-e")
    term.wait("42")
    term.keys("Enter", "A", "0", "C-e")
    term.wait("411")
    # Running leaves the cell, and entering it again is in normal mode
    term.wait("CELL")
    term.keys("Enter")
    term.wait("NOR")


def test_search(term: Terminal) -> None:
    term.start("one.ipynb")
    term.keys("Enter", "/", "4", "1", "Enter")
    term.wait("Cell 2")
    term.wait("NOR")
    term.keys("c", "9", "Escape")
    assert term.save()[1] == "1 + 9"


def test_search_repeat(term: Terminal) -> None:
    notebook(term.tmp / "one.ipynb", "ab 1\nAB 2\nab 3", "x", "ab 4")
    term.start("one.ipynb")
    # The first match is under the cursor, so searching moves on to the next one
    term.keys("Enter", "/", "a", "b", "Enter", "r", "-")
    assert term.save() == ["ab 1\n-- 2\nab 3", "x", "ab 4"]
    term.keys("n", "n")
    term.wait("Cell 3")
    term.keys("r", "+", "n")
    term.wait("Cell 1")
    term.keys("r", "*", "N", "r", "/")
    assert term.save() == ["** 1\n-- 2\n// 3", "x", "++ 4"]
    # Patterns are regular expressions
    term.keys("/", "[", "0", "-", "9", "]", "Enter")
    term.wait("NOR")
    term.keys("r", "N")
    assert term.save()[0] == "** 1\n-- 2\n// N"
    term.keys("/", "z", "z", "Enter")
    term.wait("no matches")


def test_command_line(term: Terminal) -> None:
    term.start("one.ipynb")
    term.keys("Enter", "x", "d", ":", "w", "Enter")
    term.wait("NOR")
    end = time.monotonic() + 8
    while "import os" in (term.tmp / "one.ipynb").read_text():
        assert time.monotonic() < end
        time.sleep(0.05)


def test_clipboard_and_comment(term: Terminal) -> None:
    term.start("one.ipynb")
    term.keys("Enter", "x", "Space", "y", "Space", "p", "Space", "c")
    assert term.save()[0] == "import os\n# import os\nfoo = bar(1, 2)\nprint('hi')"


def test_insert_shortcuts(term: Terminal) -> None:
    term.start("one.ipynb")
    term.keys("Enter", "o", "a", "b", "Space", "c", "d", "C-w", "x", "Escape")
    assert term.save()[0] == CODE.replace("os\n", "os\nab x\n")


def test_external_editor(term: Terminal) -> None:
    script = term.tmp / "editor.sh"
    script.write_text('#!/bin/sh\necho "edited = 1" > "$1"\n')
    script.chmod(0o755)
    term.start("one.ipynb", args=f"--external-editor {script}")
    term.keys("Enter", "Space", "x")
    term.wait("edited = 1")
    term.keys("x", "r", "z")
    assert term.save()[0] == "z" * 10


def test_text_file_uses_helix_keys(term: Terminal) -> None:
    (term.tmp / "file.txt").write_text("one = 1\ntwo = 2\n")
    term.start("file.txt", ready="one = 1")
    term.wait("NOR")
    term.keys("x", "d", "C-s")
    time.sleep(1)
    assert (term.tmp / "file.txt").read_text() == "two = 2\n"


def test_config_is_kept_separate(term: Terminal) -> None:
    folder = (
        "Library/Application Support/euporie" if sys.platform == "darwin" else ".config/euporie"
    )
    path = term.tmp / "home" / folder / "config.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"notebook": {"line_numbers": False, "edit_mode": "vi"}}))
    term.start("one.ipynb")
    term.keys("Enter")
    screen = term.wait("NOR")
    assert "1▕" not in screen  # the setting for line numbers was inherited
    term.keys("Escape", "l")
    time.sleep(1)
    saved = json.loads(path.read_text())
    assert saved["notebook"] == {"line_numbers": False, "edit_mode": "vi"}
    assert "hxnb" in saved


def test_micro_mode_still_works(term: Terminal) -> None:
    term.start("one.ipynb", args="--edit-mode micro")
    term.keys("Enter", "x", "d")
    assert term.save()[0] == "xd" + CODE


def test_escape_closes_completions(term: Terminal) -> None:
    term.start("one.ipynb")
    term.keys("j", "Enter", "o", "i", "m", "p", "o")
    time.sleep(1.5)
    term.keys("Escape")
    term.wait("NOR")
    term.keys("x", "d")
    assert term.save()[1] == "1 + 41"


def test_dialogs_accept_text(term: Terminal) -> None:
    term.start("one.ipynb", "two.ipynb")
    # Dialogs must get plain text input, even when opened from normal mode
    term.keys("Enter", "x", "C-o")
    term.wait("Open")
    term.keys("J", "K", "j", "x", "d", "w")
    term.wait("JKjxdw")
    term.keys("Escape")
    term.wait("JKjxdw", gone=True)
    term.wait("NOR")
    assert term.save("two.ipynb") == ["second = 2"]


def test_quitting_with_unsaved_changes(term: Terminal) -> None:
    term.start("one.ipynb")
    term.keys("Enter", "x", "d", ":", "q", "Enter")
    term.wait("unsaved")
    term.keys("Escape")
    term.wait("unsaved", gone=True)
    term.keys("u")
    assert term.save()[0] == CODE


def test_markdown_cells(term: Terminal) -> None:
    term.start("one.ipynb")
    term.keys("j", "m", "Enter")
    term.wait("NOR")
    term.keys("x", "c", "#", "Space", "H", "e", "y", "Escape")
    term.wait("# Hey")
    term.keys("C-e")
    term.wait("CELL")
    term.wait("# Hey", gone=True)
    assert term.save()[1] == "# Hey"


def test_pasting_from_the_terminal(term: Terminal) -> None:
    term.start("one.ipynb")
    term.tmux("set-buffer", "ddd\n  xx")
    term.keys("j", "Enter")
    term.wait("NOR")
    term.tmux("paste-buffer", "-p")
    time.sleep(0.5)
    assert term.save()[1] == "ddd\n  xx1 + 41"
    term.keys("u")
    assert term.save()[1] == "1 + 41"


def test_cell_commands_still_work(term: Terminal) -> None:
    term.start("one.ipynb")
    term.keys("b", "Enter", "i", "n", "e", "w", "Escape", "Escape")
    term.wait("CELL")
    assert term.save() == [CODE, "new", "1 + 41"]
    term.keys("d", "d")
    assert term.save() == [CODE, "1 + 41"]
    term.keys("z")
    assert term.save() == [CODE, "new", "1 + 41"]


def test_other_edit_modes_can_be_chosen(term: Terminal) -> None:
    term.start("one.ipynb", args="--edit-mode vi")
    term.keys("Enter", "d", "w")
    assert term.save()[0].startswith("os\n")


def test_first_key_after_opening_a_notebook_with_outputs(term: Terminal) -> None:
    path = term.tmp / "one.ipynb"
    data = json.loads(path.read_text())
    data["cells"][0]["outputs"] = [
        {"output_type": "stream", "name": "stderr", "text": "a warning\n"},
        {"output_type": "stream", "name": "stdout", "text": "output\n"},
    ]
    path.write_text(json.dumps(data))
    term.start("one.ipynb", "two.ipynb")
    term.keys("K")
    term.wait("a warning")
    term.wait("▌Cell ")
    time.sleep(0.3)
    term.keys("Space", "k")
    term.wait("Restart kernel")


def test_editing_continues_after_switching_files(term: Terminal) -> None:
    term.start("one.ipynb", "two.ipynb")
    term.keys("Enter", "g", "p")
    term.wait("import os")
    term.wait("▌Cell ")
    term.keys("j", "Enter")
    term.wait("NOR")
    term.keys("g", "n")
    term.wait("second = 2")
    term.keys("g", "p")
    term.wait("Cell 2")
    term.wait("NOR")
    term.keys("x", "r", "z")
    assert term.save() == [CODE, "zzzzzz"]


def test_quotes(term: Terminal) -> None:
    notebook(term.tmp / "one.ipynb", "", "")
    term.start("one.ipynb")
    term.keys("Enter", "i", '"')
    assert term.save()[0] == '""'
    # Deleting the first quote deletes the pair
    term.keys("BSpace")
    assert term.save()[0] == ""
    term.keys(*'print("hi", f"', "{", "x", "}", '"', ")", "Escape")
    term.wait("NOR")
    assert term.save()[0] == 'print("hi", f"{x}")'
    # Quotes are still used for registers in normal mode, and "." and "u" work
    term.keys('"', "a")
    term.wait('NOR "a')
    term.keys("Escape", "u")
    assert term.save()[0] == ""


def test_quotes_are_not_paired_in_text(term: Terminal) -> None:
    notebook(term.tmp / "one.ipynb", "", "")
    term.start("one.ipynb")
    term.keys("m", "Enter", "i", "'", '"', "Escape")
    term.wait("NOR")
    assert term.save()[0] == "'\""
