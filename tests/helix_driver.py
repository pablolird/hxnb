"""Drive the real ``hx`` binary through a pseudo-terminal."""

from __future__ import annotations

import fcntl
import os
import pty
import select
import shutil
import signal
import struct
import tempfile
import termios
import time
from pathlib import Path

HX = shutil.which("hx")
CONFIG = """
[editor]
auto-pairs = false
auto-completion = false
auto-format = false
default-yank-register = '"'
[editor.lsp]
enable = false
"""
NAMES = {
    "esc": b"\x1b", "ret": b"\r", "left": b"\x1b[D", "right": b"\x1b[C",
    "up": b"\x1b[A", "down": b"\x1b[B", "backspace": b"\x7f",
}  # fmt: skip


def encode(key: str) -> bytes:
    """Convert a key name to the bytes a terminal would send."""
    if key in NAMES:
        return NAMES[key]
    if key.startswith("A-") and len(key) == 3:
        return b"\x1b" + key[2:].encode()
    if key.startswith("c-") and len(key) == 3:
        return bytes([ord(key[2]) - 96])
    return key.encode()


def run_hx(text: str, keys: list[str], suffix: str = ".py", timeout: float = 15) -> str:
    """Open a file in Helix, type some keys, save it, and return the new contents."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"file{suffix}"
        path.write_text(text)
        (Path(tmp) / "config.toml").write_text(CONFIG)
        pid, fd = pty.fork()
        if pid == 0:
            os.environ.update(XDG_CONFIG_HOME=tmp, XDG_CACHE_HOME=tmp, TERM="xterm-256color")
            os.execv(HX, [HX, "-c", f"{tmp}/config.toml", "--log", f"{tmp}/log", str(path)])
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 120, 0, 0))
        output = b""
        deadline = time.monotonic() + timeout

        def read(duration: float, until: bytes = b"") -> bool:
            """Collect output for a while, returning whether Helix is still running."""
            nonlocal output
            end = min(time.monotonic() + duration, deadline)
            while (left := end - time.monotonic()) > 0:
                if not select.select([fd], [], [], left)[0]:
                    break
                try:
                    data = os.read(fd, 65536)
                except OSError:
                    return False
                if not data:
                    return False
                if b"\x1b[c" in data:
                    os.write(fd, b"\x1b[?62;c")
                output += data
                if until and until in output:
                    break
            return True

        try:
            alive = read(5, until=b"NOR")
            assert alive, output[-2000:]
            read(0.03)
            # An escape has to arrive on its own, or it looks like the Alt key
            for key in keys:
                os.write(fd, encode(key))
                read(0.012 if key == "esc" else 0.002)
            os.write(fd, b"\x1b")
            read(0.02)
            os.write(fd, b":wq!\r")
            while read(1) and time.monotonic() < deadline:
                pass
            assert time.monotonic() < deadline, f"Helix did not exit: {keys}"
        finally:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            os.waitpid(pid, 0)
            os.close(fd)
        return path.read_text()
