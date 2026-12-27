"""Draw the banner and the icon.

Usage: uv run --no-project --with fonttools python docs/logo.py FONT_FOLDER

The folder needs JetBrains Mono's ExtraBold and Medium styles. The letters are saved as
outlines, because images on GitHub cannot load fonts.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

from fontTools.pens.svgPathPen import SVGPathPen
from fontTools.pens.transformPen import TransformPen
from fontTools.ttLib import TTFont

DOCS = Path(__file__).resolve().parent
BG, LINE, TEXT, MUTED = "#15131f", "#2f2945", "#f1edff", "#a69dc4"
PURPLE, ORANGE, BLUE, GREEN = "#c39bff", "#ff9d5c", "#8ab4ff", "#9ce5a5"
PERIOD = 7  # seconds for one turn


class Font:
    """Converts text to outlines."""

    def __init__(self, path: Path) -> None:
        self.font = TTFont(path)
        self.glyphs = self.font.getGlyphSet()
        self.units = self.font["head"].unitsPerEm

    def advance(self, size: float) -> float:
        return self.glyphs["a"].width * size / self.units

    def text(self, text: str, x: float, y: float, size: float, fill: str) -> str:
        scale = size / self.units
        pen = SVGPathPen(self.glyphs, ntos=lambda v: f"{v:.1f}".rstrip("0").rstrip("."))
        for char in text:
            glyph = self.glyphs[self.font.getBestCmap()[ord(char)]]
            glyph.draw(TransformPen(pen, (scale, 0, 0, -scale, x, y)))
            x += glyph.width * scale
        return f'<path fill="{fill}" d="{pen.getCommands()}"/>'


def helix(x: float, y: float, count: int, gap: float, height: float, turns: float) -> str:
    """Draw an animated double helix made of block cursors.

    The bases move up and down in a sine wave, each a little later than the last. Negative
    delays set the phase, so it is still a helix when the animation is paused.
    """
    out = []
    for i in range(count):
        phase = (i / count * turns) % 1
        delay = f"animation-delay:{-phase * PERIOD - PERIOD:.2f}s"
        depth = f"animation-delay:{-((phase + 0.25) % 1) * PERIOD - PERIOD:.2f}s"
        out.append(f'<g transform="translate({x + i * gap:.1f} {y})">')
        out.append(
            f'<path class="rung" style="{delay}" stroke="{LINE}" stroke-width="3" '
            f'vector-effect="non-scaling-stroke" d="M0 {-height}V{height}"/>'
        )
        for name, colour in (("a", PURPLE), ("b", ORANGE)):
            out.append(
                f'<g class="{name}" style="{delay}"><rect class="d{name}" style="{depth}" '
                f'x="-6" y="-11" width="12" height="22" rx="2" fill="{colour}"/></g>'
            )
        out.append("</g>")
    return "".join(out)


def css(height: float) -> str:
    wave = f"{PERIOD / 2}s cubic-bezier(.37,0,.63,1) infinite alternate"
    return f"""
.a{{animation:a {wave}}}.b{{animation:b {wave}}}.rung{{animation:r {wave}}}
.da{{animation:near {wave}}}.db{{animation:far {wave}}}
@keyframes a{{from{{transform:translateY({-height}px)}}to{{transform:translateY({height}px)}}}}
@keyframes b{{from{{transform:translateY({height}px)}}to{{transform:translateY({-height}px)}}}}
@keyframes r{{from{{transform:scaleY(1)}}to{{transform:scaleY(-1)}}}}
@keyframes near{{from{{transform:scale(1.15);opacity:1}}to{{transform:scale(.7);opacity:.45}}}}
@keyframes far{{from{{transform:scale(.7);opacity:.45}}to{{transform:scale(1.15);opacity:1}}}}
.mode{{opacity:0;animation:mode 12s step-end infinite}}
@keyframes mode{{0%{{opacity:1}}25%{{opacity:0}}100%{{opacity:0}}}}
@media (prefers-reduced-motion:reduce){{
.a,.b,.rung,.da,.db{{animation-play-state:paused}}
.mode{{animation:none}}.mode.still{{opacity:1}}}}"""


def banner(bold: Font, medium: Font) -> str:
    width, height, size = 1200, 340, 150
    step = bold.advance(size)
    x, base = 64, 176
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" '
        f'aria-label="hxnb: Jupyter notebooks with Helix keys, in your terminal">',
        f"<style>{css(66)}</style>",
        f'<clipPath id="card"><rect width="{width}" height="{height}" rx="18"/></clipPath>',
        f'<g clip-path="url(#card)"><rect width="{width}" height="{height}" fill="{BG}"/>',
        # The name is a selection, with the block cursor on its last letter
        f'<rect x="{x}" y="50" width="{step * 3:.1f}" height="150" fill="#3b2f63"/>',
        f'<rect x="{x + step * 3:.1f}" y="50" width="{step:.1f}" height="150" fill="{PURPLE}"/>',
        bold.text("hxn", x, base, size, TEXT),
        bold.text("b", x + 3 * step, base, size, BG),
        medium.text("Jupyter notebooks. Helix keys. Your terminal.", x, 250, 20, MUTED),
        helix(662, 146, 20, 25.5, 66, 1.6),
        f'<rect y="296" width="{width}" height="44" fill="#221d33"/>',
    ]
    modes = (("CELL", BLUE), ("NOR", PURPLE), ("SEL", ORANGE), ("INS", GREEN))
    for i, (mode, colour) in enumerate(modes):
        still = " still" if mode == "NOR" else ""
        out.append(
            f'<g class="mode{still}" style="animation-delay:{i * 3 - 12}s">'
            f'<rect y="296" width="116" height="44" fill="{colour}"/>'
            f"{bold.text(mode, 58 - len(mode) * 6, 325, 20, BG)}</g>"
        )
    out += [
        medium.text("helix.ipynb", 140, 325, 20, TEXT),
        medium.text("Python 3", 1040, 325, 20, MUTED),
        f'<circle cx="1160" cy="318" r="6" fill="none" stroke="{MUTED}" stroke-width="2"/>',
        "</g></svg>",
    ]
    return "".join(out)


def icon() -> str:
    """Draw a notebook cell with one turn of the helix inside."""
    out = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" role="img" aria-label="hxnb">',
        f'<rect x="8" y="8" width="240" height="240" rx="44" fill="{BG}" '
        f'stroke="{PURPLE}" stroke-width="8"/>',
    ]
    count, reach = 5, 58
    bases = []
    for i in range(count):
        angle = math.pi * (0.5 + i / (count - 1))
        x, dy, depth = 52 + i * 38, reach * math.sin(angle), math.cos(angle)
        out.append(
            f'<path stroke="#4a3f70" stroke-width="7" d="M{x} {128 - dy:.1f}V{128 + dy:.1f}"/>'
        )
        bases += [(depth, x, 128 + dy, PURPLE), (-depth, x, 128 - dy, ORANGE)]
    for depth, x, y, colour in sorted(bases):
        s = 1 + 0.15 * depth
        out.append(
            f'<rect x="{x - 14 * s:.1f}" y="{y - 21 * s:.1f}" width="{28 * s:.1f}" '
            f'height="{42 * s:.1f}" rx="4" fill="{colour}"/>'
        )
    return "".join(out) + "</svg>"


def main() -> None:
    folder = Path(sys.argv[1])

    def font(style: str) -> Font:
        return Font(next(folder.glob(f"JetBrainsMono*-{style}.ttf")))

    (DOCS / "banner.svg").write_text(banner(font("ExtraBold"), font("Medium")) + "\n")
    (DOCS / "icon.svg").write_text(icon() + "\n")


if __name__ == "__main__":
    main()
