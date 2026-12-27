# hxnb

A terminal Jupyter notebook editor with [Helix](https://helix-editor.com) editing inside
the cells. It is a small layer on top of [euporie](https://github.com/joouha/euporie),
which provides the kernels, rendering, completion and everything else.

## Install

Needs Python 3.11 or later and [uv](https://docs.astral.sh/uv/). From a clone of this
repository:

```sh
uv tool install .
hxnb notebook.ipynb another.ipynb
```

Having `hx` installed is optional: it is only used to open a cell in the real Helix.

## Keys

The status bar shows where you are: `CELL` when a cell is selected, and `NOR`, `SEL` or
`INS` when you are editing one. `Enter` edits a cell, and `Esc` in normal mode leaves it.

### With a cell selected (`CELL`)

| Key | Action |
|---|---|
| `J` / `K` | Next / previous file |
| `Space` then `f` `e` `r` `k` `t` `s` `h` | Open the File, Edit, Run, Kernel, Tabs, Settings or Help menu |
| `j` / `k` | Next / previous cell |
| `Shift+Down` / `Shift+Up` | Extend the selection of cells |
| `a` / `b` | Add a cell above / below |
| `dd`, `z` | Delete cells, undo deleting cells |
| `x` `c` `v` | Cut, copy, paste cells |
| `m` / `y` | Change to markdown / code |
| `f` | Format cells |
| `e` | Edit the cell in the real Helix |
| `:` | Command line (`:w`, `:q`, `:wq`, `:bn`, `:bp`, `:bc`, `:o`) |

`Ctrl+E` runs a cell and `Ctrl+R` runs it and moves to the next. Both work in every mode.

### While editing (`NOR` and `SEL`)

| Keys | |
|---|---|
| Move | `h j k l` `w b e W B E` `f t F T` `Alt+.` `gg ge gh gl gs` `<n>G` `]p [p` `Ctrl+D` `Ctrl+U` |
| Select | `v` `x` `X` `Alt+x` `%` `;` `Alt+;` `Alt+:` `_` |
| Change | `i a I A o O` `c d` `Alt+c` `Alt+d` `r` `R` `y p P` `u U` `.` `J` `> <` `~` `` ` `` `` Alt+` `` `Ctrl+A` `Ctrl+X` `Ctrl+C` `]Space` `[Space` |
| Match | `mm` `mi` `ma` (with `w W p m` or any pair) `ms` `md` `mr` |
| Search | `/` `?` `n` `N`, across every cell. `*` searches for the selection: follow it with `n` |
| Registers | `"a` to `"z`, `"+` for the clipboard, `"_` to discard |
| Space | `y p P R` clipboard, `c` comment, `k` documentation, `x` open in real Helix, `m` menus, `?` commands |
| Files | `gn` / `gp` next / previous file |

`j` on the last line of a cell moves into the next cell, and `k` on the first line moves
into the previous one. `=` formats the cell, and `:` opens the command line.

### While inserting (`INS`)

Completion and automatic brackets come from euporie, and hxnb also pairs quotes in code.
`Ctrl+W` deletes the previous word, `Ctrl+U` and `Ctrl+K` delete to the start and end of
the line, and `Ctrl+D` deletes the next character. `Esc` returns to normal mode.

### Not supported

Multiple cursors (`C`, `s`, `S`, `K`, `&`), macros, and tree-sitter objects such as
`mif`. Use `Space` `x` to open the cell in the real Helix for those.

## Configuration

Settings come from the `notebook` section of euporie's `config.json`, then the `hxnb`
section. Changes made in hxnb are only saved to the latter, so `euporie-notebook` is
unaffected. Set `edit_mode` to `micro`, `emacs` or `vi` to turn the Helix keys off.

## Development

```sh
uv sync
uv run pytest -n 6                              # needs tmux; compares with hx if installed
uv run python tests/fuzz_against_helix.py 400 7 # look for differences from hx (cases, seed)
```

- `src/hxnb/engine.py`: the Helix editing model, with no dependencies.
- `src/hxnb/helix.py`: connects the engine to the cells, and holds the key bindings.
- `src/hxnb/quotes.py`: decides when typing a quote adds or skips its pair.
- `src/hxnb/app.py`: the application, its settings, and the changes made to euporie.

euporie is pinned to an exact version because hxnb relies on its internals. Run the tests
when changing it.
