"""Record the README's GIFs from the real application.

Usage: python docs/record.py AGG [SCENE...]

Runs hxnb inside tmux, types each scene's keys, and renders what the terminal received
with agg (https://github.com/asciinema/agg). The strip at the bottom of the recordings,
which shows the keys, is tmux's status bar and not part of hxnb. The Python running this
needs hxnb, ipykernel, matplotlib, numpy and ruff.
"""

from __future__ import annotations

import codecs
import fcntl
import json
import os
import pty
import shlex
import struct
import subprocess
import sys
import tempfile
import termios
import threading
import time
from pathlib import Path

DOCS = Path(__file__).resolve().parent
CACHE = Path(tempfile.gettempdir()) / "hxnb-docs-matplotlib"
COLS = 96
# background, foreground, then the 16 terminal colours
THEME = (
    "15131f,e6e1f5,15131f,ff7a93,9ce5a5,ffc46b,8ab4ff,c39bff,7fe0e6,cfc8e6,"
    "5b5475,ff9db0,b9f0bf,ffd899,adcaff,d9bfff,a8eef2,ffffff"
)
STYLES = {"cell input prompt": "fg:#8ab4ff", "cell output prompt": "fg:#ff9d5c"}
LABELS = {"Escape": "esc", "Enter": "⏎", "Space": "space", "Down": "↓", "Up": "↑", " ": "space"}

SPIRAL = """import numpy as np
import matplotlib.pyplot as plt

t = np.linspace(0, 6 * np.pi, 400)"""
PLOT = """fig, ax = plt.subplots(figsize=(11, 2.6), facecolor="#15131f")
ax.fill_between(t, np.sin(t), -np.sin(t), color="#c39bff", alpha=0.35)
ax.plot(t, np.sin(t), lw=5, color="#8ab4ff")
ax.plot(t, -np.sin(t), lw=5, color="#ff9d5c")
ax.axis("off");"""
MODEL = """def train(model, data, lr=0.1):
    for epoch in range(10):
        loss = step(model, data, lr)
        print('epoch', epoch, loss)
    return model"""


class Recorder:
    """A terminal running hxnb, whose output is saved as an asciicast."""

    def __init__(self, tmp: Path) -> None:
        self.tmp = tmp
        self.rows = 30
        self.name = f"hxnb-docs-{os.getpid()}"
        self.events: list[tuple[float, str]] = []
        self.shown: list[str] = []

    def tmux(self, *args: str) -> str:
        command = ["tmux", "-L", self.name, "-f", str(self.tmp / "tmux.conf"), *args]
        return subprocess.run(command, capture_output=True, text=True).stdout

    def start(self, *files: str, rows: int) -> None:
        self.rows = rows
        home = self.tmp / "home"
        home.mkdir()
        (self.tmp / "tmux.conf").write_text(
            "set -g default-terminal tmux-256color\n"
            "set -as terminal-features ',xterm-256color:RGB'\n"
            "set -g escape-time 0\n"
            "set -g status-style 'bg=#262138,fg=#e6e1f5'\n"
            "set -g window-status-format ''\nset -g window-status-current-format ''\n"
            "set -g status-left ''\nset -g status-right ''\n"
            "set -g status-left-length 90\nset -g status-interval 0\n"
        )
        path = f"{Path(sys.executable).parent}:{os.environ['PATH']}"
        command = (
            f"env HOME={home} MPLCONFIGDIR={CACHE} PATH='{path}' COLORTERM=truecolor {sys.executable} -m hxnb "
            f"--clipboard internal --color-depth 24 --graphics none --no-cursor-blink "
            f"--syntax-theme one-dark --accent-color '#c39bff' "
            f"--custom-styles {shlex.quote(json.dumps(STYLES))} "
            f"--log-file {self.tmp}/log.txt {' '.join(files)}"
        )
        self.pid, self.fd = pty.fork()
        if self.pid == 0:
            os.environ.update(TERM="xterm-256color", COLORTERM="truecolor", LANG="en_US.UTF-8")
            os.environ.pop("TMUX", None)
            os.chdir(self.tmp)
            os.execvp(
                "tmux",
                ["tmux", "-L", self.name, "-f", str(self.tmp / "tmux.conf"),
                 "new-session", "-x", str(COLS), "-y", str(rows), command],
            )  # fmt: skip
        fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, COLS, 0, 0))
        self.thread = threading.Thread(target=self._read, daemon=True)
        self.thread.start()
        self.wait("▌Cell ", 40)
        # Nothing here answers tmux's questions about colours, so it holds back the replies
        # to euporie's own for a while. They must not arrive while another editor is open.
        time.sleep(5)

    def _read(self) -> None:
        decode = codecs.getincrementaldecoder("utf-8")("replace").decode
        while True:
            try:
                data = os.read(self.fd, 65536)
            except OSError:
                return
            if not data:
                return
            self.events.append((time.monotonic(), decode(data)))

    def screen(self) -> str:
        return self.tmux("capture-pane", "-p")

    def wait(self, text: str, timeout: float = 15) -> None:
        end = time.monotonic() + timeout
        while text not in self.screen():
            if time.monotonic() > end:
                raise TimeoutError(f"{text!r} not on screen:\n{self.screen()}")
            time.sleep(0.05)

    def begin(self) -> None:
        """Start the recording here: everything before it is squeezed into one frame."""
        self.first = time.monotonic()

    def show(self, keys: list[str], note: str) -> None:
        caps = " ".join(f"#[bg=#c39bff,fg=#15131f,bold] {k} #[default]" for k in keys)
        caps = caps.replace(" % ", " %% ")
        self.tmux("set", "-g", "status-left", f" {caps}  #[fg=#b9b0d6]{note}")

    def press(self, keys: str, note: str = "", after: float = 0.9, gap: float = 0.28) -> None:
        """Press space-separated keys, showing them as they are typed."""
        shown = []
        for key in keys.split():
            shown.append(LABELS.get(key, key.replace("C-", "ctrl+")))
            self.show(shown, note)
            literal = ["-l"] if len(key) == 1 else []
            self.tmux("send-keys", *literal, "\\;" if key == ";" else key)
            time.sleep(gap)
        time.sleep(after)

    def type(self, text: str, note: str = "", after: float = 0.6, gap: float = 0.045) -> None:
        """Type text in insert mode."""
        self.show(["typing"], note)
        for char in text:
            key = "Enter" if char == "\n" else char
            literal = ["-l"] if len(key) == 1 else []
            self.tmux("send-keys", *literal, "\\;" if key == ";" else key)
            time.sleep(gap)
        time.sleep(after)

    def finish(self, name: str, agg: str) -> None:
        end = time.monotonic()
        self.tmux("kill-server")
        cast = self.tmp / f"{name}.cast"
        with cast.open("w") as file:
            json.dump({"version": 2, "width": COLS, "height": self.rows}, file)
            for at, data in self.events:
                if at < end:
                    file.write("\n" + json.dumps([max(0.0, at - self.first), "o", data]))
            file.write("\n" + json.dumps([end - self.first, "o", ""]) + "\n")
        subprocess.run(
            [agg, "--theme", THEME, "--font-family", "JetBrainsMono Nerd Font Mono,JetBrains Mono",
             "--font-size", "18", "--line-height", "1.25", "--fps-cap", "20",
             "--idle-time-limit", "4", "--last-frame-duration", "2.5", "--quiet",
             str(cast), str(DOCS / f"{name}.gif")],
            check=True,
        )  # fmt: skip


def notebook(path: Path, *cells: str) -> str:
    """Write a notebook. Cells which start with ``#%`` are markdown."""
    path.write_text(
        json.dumps(
            {
                "cells": [
                    {"cell_type": "markdown", "id": f"c{i}", "metadata": {}, "source": x[2:]}
                    if x.startswith("#%")
                    else {"cell_type": "code", "id": f"c{i}", "metadata": {}, "source": x,
                          "outputs": [], "execution_count": None}
                    for i, x in enumerate(cells)
                ],
                "metadata": {
                    "kernelspec": {"display_name": "Python 3", "language": "python", "name": "python3"},
                    "language_info": {"name": "python", "file_extension": ".py"},
                },
                "nbformat": 4,
                "nbformat_minor": 5,
            }
        )
    )  # fmt: skip
    return path.name


def hero(r: Recorder) -> None:
    """Edit a cell, run the notebook and see a plot."""
    r.start(notebook(r.tmp / "helix.ipynb", SPIRAL, PLOT), rows=26)
    r.press("C-r C-e")
    r.wait("[2]")
    r.press("k")
    r.begin()
    r.show(["hxnb helix.ipynb"], "")
    time.sleep(1.8)
    r.press("Enter", "edit the cell", 0.6)
    r.press("g e", "go to the last line", 0.5)
    r.press("f 6", "select up to the 6", 0.8)
    r.press(";", "keep only the cursor", 0.5)
    r.press("r 3", "replace it with a 3", 0.9)
    r.press("C-r", "run, and move to the next cell", 1.0)
    r.press("C-e", "run", 0.3)
    r.wait("[4]")
    time.sleep(3)


def select(r: Recorder) -> None:
    """Show Helix's selection-first editing."""
    r.start(notebook(r.tmp / "train.ipynb", MODEL, "train(net, batches)"), rows=16)
    r.begin()
    r.press("Enter", "edit the cell")
    r.press("w w w w", "select the next word", 0.6)
    r.press("m i (", "select inside the parentheses", 1.2)
    r.press("4 G", "go to line 4", 0.6)
    r.press("f '", "select up to the quote", 0.6)
    r.press("l", "move inside the quotes", 0.4)
    r.press("m r ' \"", "change the quotes around the cursor", 1.2)
    r.press("x", "select the line", 0.7)
    r.press("Space c", "comment it", 1.0)
    r.press("u", "undo", 0.8)
    r.press("/", "search", 0.4)
    r.type("train", "search every cell", 0.3, 0.09)
    r.press("Enter", "the next match is in another cell", 1.4)
    r.press("n", "and the one after is back here", 1.5)


def files(r: Recorder) -> None:
    """Move between notebooks, and use the menus."""
    one = notebook(r.tmp / "load.ipynb", "import json", "rows = json.load(open('rows.json'))")
    two = notebook(r.tmp / "clean.ipynb", "rows = [x for x in rows if x['ok']]", "len(rows)")
    three = notebook(r.tmp / "report.ipynb", "print(f'{len(rows)} rows')")
    r.start(one, two, three, rows=20)
    r.begin()
    time.sleep(0.8)
    r.press("J", "next file", 0.9)
    r.press("J", "next file", 0.9)
    r.press("K", "previous file", 0.9)
    r.press("j", "next cell", 0.5)
    r.press("b", "add a cell below", 0.7)
    r.press("Enter i", "edit it", 0.5)
    r.type('print("clean")', "quotes and brackets are paired", 0.7, 0.09)
    r.press("Escape Escape", "back to the notebook", 0.6)
    r.press("Space r", "open the Run menu", 1.6)
    r.press("Escape", "", 0.8)


def helix(r: Recorder) -> None:
    """Open a cell in the real Helix, for multiple cursors."""
    cell = "red = load('red.csv')\ngreen = load('green.csv')\nblue = load('blue.csv')"
    r.start(notebook(r.tmp / "colours.ipynb", cell), rows=16)
    r.begin()
    time.sleep(0.6)
    r.press("e", "open the cell in the real Helix", 0.3)
    r.wait("1 sel")
    time.sleep(1.2)
    r.press("%", "select everything", 0.6)
    r.press("s", "select matches inside it", 0.3)
    r.type("load", "", 0.5, 0.1)
    r.press("Enter", "three cursors", 1.0)
    r.press("c", "change them all", 0.4)
    r.type("pd.read_csv", "", 0.6, 0.08)
    r.press("Escape", "", 0.5)
    r.type(":wq", "save, and return to the notebook", 0.4, 0.12)
    r.press("Enter", "back in hxnb", 0.2)
    r.wait("Cell 1")
    time.sleep(2)


SCENES = {"hero": hero, "select": select, "files": files, "helix": helix}


def main() -> None:
    """Record the chosen scenes, or all of them."""
    agg, *names = sys.argv[1:]
    for name in names or SCENES:
        with tempfile.TemporaryDirectory() as tmp:
            recorder = Recorder(Path(tmp).resolve())
            try:
                SCENES[name](recorder)
                recorder.finish(name, agg)
            finally:
                recorder.tmux("kill-server")
        print(name, (DOCS / f"{name}.gif").stat().st_size // 1024, "KB")


if __name__ == "__main__":
    main()
