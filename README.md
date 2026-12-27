<div align="center">

<img src="docs/banner.svg" alt="hxnb: Jupyter notebooks with Helix keys, in your terminal" width="100%">

<br><br>

[![License: MIT](https://img.shields.io/badge/license-MIT-c39bff?style=flat-square&labelColor=15131f)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-8ab4ff?style=flat-square&labelColor=15131f&logo=python&logoColor=white)](pyproject.toml)
[![Built on euporie 2.10.4](https://img.shields.io/badge/built_on-euporie_2.10.4-ff9d5c?style=flat-square&labelColor=15131f)](https://github.com/joouha/euporie)
[![Tested against hx](https://img.shields.io/badge/tested_against-hx-9ce5a5?style=flat-square&labelColor=15131f)](#tested-against-the-real-helix)
[![Linted with Ruff](https://img.shields.io/badge/lint-ruff-ffc46b?style=flat-square&labelColor=15131f&logo=ruff&logoColor=white)](https://github.com/astral-sh/ruff)

**Open, edit and run Jupyter notebooks without leaving the terminal or your Helix habits.**

[Install](#install) · [Tour](#tour) · [Keys](#keys) · [Configuration](#configuration) · [How it works](#how-it-works)

<br>

<img src="docs/hero.gif" alt="Changing a number in a cell with Helix keys, then running the notebook and seeing its plot change" width="860">

</div>

## Why

Modal editing in a notebook usually means Vim. hxnb is for hands that know
[Helix](https://helix-editor.com), where you select first and then act.

It puts Helix's editing model inside the cells, on top of
[euporie](https://github.com/joouha/euporie), which provides the kernels, rendering and
completion.

- **Select, then act.** Motions, text objects, surround, registers, counts and `Alt+.`
- **One notebook, not many boxes.** `j` and `k` walk between cells, and search covers them all.
- **Plots in the terminal.** Sharp in terminals with kitty, iTerm2 or sixel graphics, and
  drawn with coloured blocks anywhere else, as in these recordings.
- **The real Helix is one key away**, for multiple cursors and everything else.

## Install

You need Python 3.11 or later and [uv](https://docs.astral.sh/uv/).

```sh
uv tool install git+https://github.com/pablolird/hxnb
hxnb notebook.ipynb another.ipynb
```

Notebooks run on the Jupyter kernels you already have. To add one for a project, run this
in its environment:

```sh
python -m ipykernel install --user --name my-project
```

Installing `hx` is optional. It is only used to open a cell in the real Helix.

## Tour

The strip at the bottom of each recording shows the keys being pressed. It is not part of
hxnb.

### Select first, then act

`mi(` selects inside the parentheses, `mr'"` changes the quotes around the cursor,
`Space` `c` comments the line, and `/` searches every cell.

<img src="docs/select.gif" alt="Selecting inside parentheses, changing quotes, commenting a line and searching across cells" width="860">

### Several notebooks at once

`J` and `K` switch files, `b` adds a cell, and `Space` plus a letter opens a menu. Brackets
and quotes are paired as you type.

<img src="docs/files.gif" alt="Switching between three notebooks, adding a cell and opening the Run menu" width="860">

### Need multiple cursors? Borrow the real Helix

`e` opens the cell in `hx`. Save and quit, and the result is back in your notebook.

<img src="docs/helix.gif" alt="Opening a cell in Helix, editing three lines with three cursors and returning to the notebook" width="860">

## Keys

The status bar shows where you are:

| | |
|---|---|
| `CELL` | A cell is selected. `Enter` edits it |
| `NOR` | Editing a cell, in normal mode. `Esc` goes back to `CELL` |
| `SEL` | Editing a cell, extending the selection. `v` starts and ends it |
| `INS` | Typing. `Esc` goes back to `NOR` |

`Ctrl+E` runs a cell and `Ctrl+R` runs it and moves to the next. Both work in every mode.

<details open>
<summary><b>With a cell selected</b> (<code>CELL</code>)</summary>

| Key | Action |
|---|---|
| `j` / `k` | Next / previous cell |
| `J` / `K` | Next / previous file |
| `Shift+Down` / `Shift+Up` | Extend the selection of cells |
| `a` / `b` | Add a cell above / below |
| `dd`, `z` | Delete cells, undo deleting cells |
| `x` `c` `v` | Cut, copy, paste cells |
| `m` / `y` | Change to markdown / code |
| `f` | Format cells |
| `e` | Edit the cell in the real Helix |
| `Space` then `f` `e` `r` `k` `t` `s` `h` | Open the File, Edit, Run, Kernel, Tabs, Settings or Help menu |
| `:` | Command line (`:w`, `:q`, `:wq`, `:bn`, `:bp`, `:bc`, `:o`) |

</details>

<details open>
<summary><b>While editing</b> (<code>NOR</code> and <code>SEL</code>)</summary>

| | Keys |
|---|---|
| Move | `h j k l` `w b e W B E` `f t F T` `Alt+.` `gg ge gh gl gs` `<n>G` `]p [p` `Ctrl+D` `Ctrl+U` |
| Select | `v` `x` `X` `Alt+x` `%` `;` `Alt+;` `Alt+:` `_` |
| Change | `i a I A o O` `c d` `Alt+c` `Alt+d` `r` `R` `y p P` `u U` `.` `J` `> <` `~` `` ` `` `` Alt+` `` `Ctrl+A` `Ctrl+X` `Ctrl+C` `]Space` `[Space` |
| Match | `mm` `mi` `ma` (with `w W p m` or any pair) `ms` `md` `mr` |
| Search | `/` `?` `n` `N`, across every cell. `*` searches for the selection: follow it with `n` |
| Registers | `"a` to `"z`, `"+` for the clipboard, `"_` to discard |
| Space | `y p P R` clipboard, `c` comment, `k` documentation, `x` open in the real Helix, `m` menus, `?` commands |
| Files | `gn` / `gp` next / previous file |

`j` on the last line of a cell moves into the next cell, and `k` on the first line moves
into the previous one. `=` formats the cell, and `:` opens the command line.

</details>

<details>
<summary><b>While typing</b> (<code>INS</code>)</summary>

| Key | Action |
|---|---|
| `Ctrl+W` | Delete the previous word |
| `Ctrl+U` / `Ctrl+K` | Delete to the start / end of the line |
| `Ctrl+D` | Delete the next character |

</details>

**Not supported:** multiple cursors (`C`, `s`, `S`, `K`, `&`), macros, and tree-sitter
objects such as `mif`. Use `Space` `x` to open the cell in the real Helix for those.

## Configuration

Settings come from the `notebook` section of euporie's `config.json`, then the `hxnb`
section. Changes made in hxnb are only saved to the latter, so `euporie-notebook` is
unaffected. The file is in `~/.config/euporie/` on Linux and
`~/Library/Application Support/euporie/` on macOS.

This gives you the look of the recordings:

```json
{
  "hxnb": {
    "syntax_theme": "one-dark",
    "accent_color": "#c39bff",
    "custom_styles": {
      "cell input prompt": "fg:#8ab4ff",
      "cell output prompt": "fg:#ff9d5c"
    }
  }
}
```

Set `edit_mode` to `micro`, `emacs` or `vi` to turn the Helix keys off, and run
`hxnb --help` to see every setting.

## How it works

```mermaid
flowchart LR
    K([Your keys]) --> H["<b>helix.py</b><br>bindings, search,<br>clipboard"]
    H <-->|text + selection| E["<b>engine.py</b><br>the Helix model,<br>no dependencies"]
    H <--> U["<b>euporie</b><br>cells, kernels,<br>rendering"]
    U <--> J([Jupyter kernel])
    E -.->|compared in tests| X(["the real hx"])
```

| File | |
|---|---|
| [`engine.py`](src/hxnb/engine.py) | The Helix editing model: text, selection and key in, text and selection out |
| [`helix.py`](src/hxnb/helix.py) | Connects the engine to the cells, and holds the key bindings |
| [`quotes.py`](src/hxnb/quotes.py) | Decides when typing a quote adds or skips its pair |
| [`app.py`](src/hxnb/app.py) | The application, its settings, and the changes made to euporie |

euporie is pinned to an exact version because hxnb relies on its internals. Run the tests
when changing it.

### Tested against the real Helix

The engine knows nothing about terminals, so the tests can type the same keys into it and
into the real `hx`, and compare the text and selections. A fuzzer does the same with random
sequences. About 99% of them match Helix 25.07.1. The known differences are corner cases,
such as where the cursor lands after `Ctrl+A`.

## Development

```sh
uv sync
uv run pytest -n 6                              # needs tmux; compares with hx if installed
uv run python tests/fuzz_against_helix.py 400 7 # look for differences from hx (cases, seed)
uv run ruff check .
```

The images are made by [`docs/record.py`](docs/record.py), which drives the real
application, and [`docs/logo.py`](docs/logo.py).

## Credits

hxnb stands on [euporie](https://github.com/joouha/euporie) by Josiah Outram Halstead, and
copies the editing model of [Helix](https://github.com/helix-editor/helix). It is not
affiliated with either project, or with Jupyter.

<div align="center">
<br>
<img src="docs/icon.svg" alt="" width="72">
<br>
<sub><a href="LICENSE">MIT</a> © 2026 Pablo Lird</sub>
</div>
