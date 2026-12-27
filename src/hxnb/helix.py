"""Connect the Helix engine to prompt_toolkit buffers and euporie."""

from __future__ import annotations

import logging
import re
import string
from enum import StrEnum
from typing import TYPE_CHECKING
from weakref import WeakKeyDictionary, ref

from euporie.core.bars.search import find_searchable_controls, stop_search
from euporie.core.commands import get_cmd
from euporie.core.filters import buffer_is_code, insert_mode
from euporie.core.key_binding.utils import if_no_repeat
from euporie.core.keys import MoreKeys
from prompt_toolkit.application.current import get_app
from prompt_toolkit.document import Document
from prompt_toolkit.filters import Condition, buffer_has_focus, has_selection
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.key_binding.key_processor import KeyPress
from prompt_toolkit.keys import Keys
from prompt_toolkit.search import SearchDirection
from prompt_toolkit.selection import SelectionState

from hxnb.engine import INSERT, NORMAL, SELECT, Editor
from hxnb.quotes import in_empty_quotes, type_quote

if TYPE_CHECKING:
    from euporie.core.app.app import BaseApp
    from prompt_toolkit.buffer import Buffer
    from prompt_toolkit.key_binding import KeyPressEvent

log = logging.getLogger(__name__)

# The inputs which use Helix keys, mapped to the tab to which they belong
helix_buffers: WeakKeyDictionary[Buffer, object] = WeakKeyDictionary()


# The text which resulted from the last undo or redo in each input
undone_text: WeakKeyDictionary[Buffer, str] = WeakKeyDictionary()


def register_buffer(buffer: Buffer) -> None:
    """Use Helix keys for a buffer."""
    helix_buffers[buffer] = True
    save_to_undo_stack = buffer.save_to_undo_stack

    def _save_to_undo_stack(clear_redo_stack: bool = True) -> None:
        """Keep the redo stack until the text is changed.

        Otherwise, commands which do not change anything (like saving the file) would
        make it impossible to redo.
        """
        if undone_text.get(buffer) == buffer.text:
            clear_redo_stack = False
        save_to_undo_stack(clear_redo_stack)

    buffer.save_to_undo_stack = _save_to_undo_stack  # type: ignore [method-assign]


class HelixMode(StrEnum):
    """An editing mode, which euporie treats as "not inserting"."""

    HELIX = "HELIX"


class Helix:
    """The Helix state for an application."""

    def __init__(self, app: BaseApp) -> None:
        """Create a new state."""
        self.app = app
        self.editor = Editor()
        self.message = ""
        self._buffer: ref[Buffer] | None = None
        self._undo_depth = 0

    # ------------------------------------------------------------------------- State

    @property
    def buffer(self) -> Buffer | None:
        """The focused buffer, if it uses Helix keys."""
        layout = getattr(self.app, "layout", None)
        buffer = layout.current_buffer if layout else None
        if buffer is None or buffer not in helix_buffers:
            return None
        if self._buffer is None or self._buffer() is not buffer:
            # Always start in normal mode when moving to another cell
            self.reset()
            self._buffer = ref(buffer)
        return buffer

    @property
    def mode(self) -> str | None:
        """The current mode, or None if the focused control does not use Helix keys."""
        return self.editor.mode if self.buffer is not None else None

    @property
    def status(self) -> str:
        """Text describing the mode, for the status bar."""
        if self.buffer is None:
            return "CELL"
        return f"{self.editor.status}  {self.message}" if self.message else self.editor.status

    def reset(self) -> None:
        """Return to normal mode."""
        self.editor.cancel()
        self.editor.mode = NORMAL
        self.editor.insertion = None
        self.message = ""
        self._buffer = None

    # ---------------------------------------------------------- Buffer synchronisation

    def pull(self, buffer: Buffer) -> None:
        """Load the engine's text and selection from a buffer."""
        cursor = buffer.cursor_position
        state = buffer.selection_state
        anchor = state.original_cursor_position if state else cursor
        self.editor.is_code = buffer.name == "code"
        self.editor.load(buffer.text, anchor, cursor + 1 if anchor <= cursor else cursor)

    def push(self, buffer: Buffer) -> None:
        """Update a buffer from the engine."""
        editor = self.editor
        source = editor.source
        cursor = min(editor.cursor, len(source))
        if source != buffer.text:
            buffer.save_to_undo_stack()
            buffer.document = Document(source, cursor)
        else:
            buffer.cursor_position = cursor
        buffer.suggestion = None
        buffer.complete_state = None
        # A selection of one character looks the same as the block cursor
        forward = editor.anchor < editor.head
        if editor.mode == INSERT or (forward and editor.end - editor.start == 1):
            buffer.selection_state = None
        else:
            buffer.selection_state = SelectionState(editor.anchor)

    def press(self, key: str) -> None:
        """Handle a key in normal or select mode."""
        buffer = self.buffer
        if buffer is None:
            return
        editor = self.editor
        self.message = ""
        self.pull(buffer)
        before = buffer.text, buffer.cursor_position
        editor.handle(key)
        if editor.mode == INSERT:
            if buffer.read_only():
                editor.mode = NORMAL
                editor.insertion = None
                self.message = "read only"
                return
            # Everything until the next escape is undone in one go
            buffer.cursor_position = before[1]
            buffer.save_to_undo_stack(clear_redo_stack=False)
            self._undo_depth = len(buffer._undo_stack)
        self.push(buffer)
        self.run_effects(buffer)

    def leave_insert(self) -> None:
        """Return from insert mode to normal mode."""
        buffer = self.buffer
        if buffer is None:
            return
        buffer.complete_state = None
        self.editor.finish_insert(buffer.text, buffer.cursor_position)
        del buffer._undo_stack[self._undo_depth :]
        self.push(buffer)

    # ----------------------------------------------------------------------- Effects

    def run_effects(self, buffer: Buffer) -> None:
        """Perform the actions which the engine requested."""
        effects, self.editor.effects = self.editor.effects, []
        for name, arg in effects:
            getattr(self, "do_" + name.replace("-", "_"))(buffer, arg)

    def do_message(self, buffer: Buffer, text: str) -> None:
        """Show a message in the status bar."""
        self.message = text

    def do_next_cell(self, buffer: Buffer, arg: object) -> None:
        """Move into the next cell."""
        get_cmd("edit-next-cell").run()

    def do_previous_cell(self, buffer: Buffer, arg: object) -> None:
        """Move into the previous cell."""
        get_cmd("edit-previous-cell").run()

    def do_next_tab(self, buffer: Buffer, arg: object) -> None:
        """Move to the next file."""
        self.app.tab_idx += 1

    def do_previous_tab(self, buffer: Buffer, arg: object) -> None:
        """Move to the previous file."""
        self.app.tab_idx -= 1

    def do_undo(self, buffer: Buffer, count: int) -> None:
        """Undo changes."""
        text = buffer.text
        for _ in range(count):
            buffer.undo()
        undone_text[buffer] = buffer.text
        if buffer.text == text:
            self.message = "already at oldest change"

    def do_redo(self, buffer: Buffer, count: int) -> None:
        """Redo changes."""
        text = buffer.text
        if undone_text.get(buffer) != text:
            # Something has been changed since the last undo
            buffer._redo_stack.clear()
        for _ in range(count):
            buffer.redo()
        undone_text[buffer] = buffer.text
        if buffer.text == text:
            self.message = "already at newest change"

    def do_copy(self, buffer: Buffer, text: str) -> None:
        """Copy text to the clipboard."""
        self.app.clipboard.set_text(text)
        self.message = "yanked to clipboard"

    def paste(self, buffer: Buffer, key: str, count: int) -> None:
        """Paste from the clipboard."""
        value = self.app.clipboard.get_data().text.replace("\r\n", "\n")
        if not value:
            return
        self.pull(buffer)
        if key == "R":
            self.editor.substitute(value * count)
        else:
            self.editor.paste(value, key == "p", count)
        self.push(buffer)

    def do_paste_after(self, buffer: Buffer, count: int) -> None:
        """Paste from the clipboard after the selection."""
        self.paste(buffer, "p", count)

    def do_paste_before(self, buffer: Buffer, count: int) -> None:
        """Paste from the clipboard before the selection."""
        self.paste(buffer, "P", count)

    def do_paste_replace(self, buffer: Buffer, count: int) -> None:
        """Replace the selection with the clipboard."""
        self.paste(buffer, "R", count)

    def do_docs(self, buffer: Buffer, arg: object) -> None:
        """Show documentation for the item under the cursor."""
        if (tab := self.app.tab) is not None:
            self.app.create_background_task(tab.current_input.inspect())

    def do_format(self, buffer: Buffer, arg: object) -> None:
        """Format the cell."""
        get_cmd("reformat-input").run()

    def do_menu(self, buffer: Buffer, arg: object) -> None:
        """Focus the menu bar."""
        open_menu("f")

    def do_palette(self, buffer: Buffer, arg: object) -> None:
        """Open the command palette."""
        get_cmd("show-command-palette").run()

    def do_command(self, buffer: Buffer, arg: object) -> None:
        """Open the command line."""
        get_cmd("activate-command-bar-alt").run()

    def do_external_editor(self, buffer: Buffer, arg: object) -> None:
        """Edit the cell in an external editor."""
        from euporie.notebook.tabs.notebook import Notebook

        if isinstance(tab := self.app.tab, Notebook):
            self.app.create_background_task(tab.cell.edit_in_editor())
        else:
            self.message = "only cells can be opened in an external editor"

    def do_scroll(self, buffer: Buffer, arg: tuple[int, bool]) -> None:
        """Move the cursor by a page, or half of one."""
        direction, whole = arg
        info = self.app.layout.current_window.render_info
        height = info.window_height if info else 20
        self.pull(buffer)
        document = buffer.document
        amount = max(1, height if whole else height // 2)
        row = document.cursor_position_row
        amount = min(amount, document.line_count - 1 - row if direction > 0 else row)
        if amount > 0:
            self.editor.move_vertical(direction * amount)
            self.push(buffer)

    # ------------------------------------------------------------------------ Search

    def search_state(self) -> object | None:
        """Return the search state shared by all of the cells."""
        return getattr(self.app.layout.current_control, "search_state", None)

    def do_search(self, buffer: Buffer, forward: bool) -> None:
        """Start searching."""
        if (state := self.search_state()) is not None:
            state.direction = SearchDirection.FORWARD if forward else SearchDirection.BACKWARD
        get_cmd("find").run()

    def accept_search(self) -> bool:
        """Run the search which was typed, returning False if it is not ours to run."""
        layout = self.app.layout
        search_bar = layout.current_control
        target = layout.search_target_buffer_control
        if target is None or target.buffer not in helix_buffers:
            return False
        if text := search_bar.buffer.text:
            search_bar.buffer.append_to_history()
        state = target.search_state
        text = text or state.text
        forward = state.direction == SearchDirection.FORWARD
        stop_search()
        # Closing the search bar can clear the previous pattern
        state.text = text
        self.search(forward, 1)
        return True

    def search(self, forward: bool, count: int) -> None:
        """Select a search result, in this cell or another."""
        control = self.app.layout.current_control
        state = self.search_state()
        if state is None or not state.text:
            self.message = "nothing to search for"
            return
        # Like Helix, ignore case unless the pattern contains a capital letter
        flags = re.MULTILINE | (re.IGNORECASE if state.text.islower() else 0)
        try:
            pattern = re.compile(state.text, flags)
        except re.error:
            pattern = re.compile(re.escape(state.text), flags)

        # The controls start with the current one, in the direction of travel
        controls = find_searchable_controls(control.search_buffer_control, control)
        buffers = [x.buffer for x in controls if x.buffer in helix_buffers]
        if not forward:
            buffers = buffers[:1] + buffers[:0:-1]
        for _ in range(count):
            if not self._search_once(pattern, buffers, forward):
                self.message = f"no matches for {state.text!r}"
                return
            current = buffers.index(self.app.layout.current_buffer)
            buffers = buffers[current:] + buffers[:current]
        self.editor.mode = NORMAL

    def _search_once(self, pattern: re.Pattern, buffers: list[Buffer], forward: bool) -> bool:
        """Select the next match, wrapping around the notebook."""
        current = buffers[0]
        self.pull(current)
        start, end = self.editor.start, self.editor.end

        def matches(buffer: Buffer) -> list[tuple[int, int]]:
            found = [x.span() for x in pattern.finditer(buffer.text) if x.end() > x.start()]
            return found if forward else found[::-1]

        here = matches(current)
        ahead = [x for x in here if (x[0] >= end if forward else x[1] <= start)]
        candidates = [(current, ahead), *((x, matches(x)) for x in buffers[1:]), (current, here)]
        for buffer, found in candidates:
            if found:
                first, last = found[0]
                buffer.cursor_position = last - 1
                buffer.selection_state = SelectionState(first) if last - first > 1 else None
                # This makes the notebook move to the cell, even if its cursor did not
                buffer._cursor_position_changed()
                return True
        return False

    def do_search_next(self, buffer: Buffer, count: int) -> None:
        """Go to the next result."""
        self.search(True, count)

    def do_search_previous(self, buffer: Buffer, count: int) -> None:
        """Go to the previous result."""
        self.search(False, count)

    def do_search_selection(self, buffer: Buffer, text: str) -> None:
        """Use the selection as the search pattern."""
        if text and (state := self.search_state()) is not None:
            state.text = re.escape(text)
            self.message = f"searching for {text.splitlines()[0]!r}"


def open_menu(letter: str) -> None:
    """Open a menu by its first letter, using euporie's own shortcut."""
    key = MoreKeys(f"A-{letter}")
    get_app().key_processor.feed(KeyPress(key), first=True)


# ---------------------------------------------------------------------- Key bindings


def helix_state() -> Helix | None:
    """Return the Helix state of the current app, if Helix keys are enabled."""
    app = get_app()
    helix = getattr(app, "helix", None)
    return helix if helix is not None and app.helix_enabled else None


@Condition
def helix_command_mode() -> bool:
    """Determine if keys are commands, as opposed to text."""
    helix = helix_state()
    return helix is not None and helix.mode in (NORMAL, SELECT)


@Condition
def helix_insert_mode() -> bool:
    """Determine if Helix is in insert mode."""
    helix = helix_state()
    return helix is not None and helix.mode == INSERT


@Condition
def helix_escapable() -> bool:
    """Determine if escape has something to do besides leaving the cell."""
    helix = helix_state()
    return helix is not None and (
        helix.mode == SELECT or (helix.mode == NORMAL and helix.editor.waiting)
    )


@Condition
def helix_waiting() -> bool:
    """Determine if Helix is part of the way through a command."""
    helix = helix_state()
    return helix is not None and helix.mode is not None and bool(helix.editor.pending)


# Keys which are not characters, mapped to the names which the engine uses
SPECIAL_KEYS = {
    **{key: key for key in ("left", "right", "up", "down", "home", "end")},
    **{key: key for key in ("backspace", "pageup", "pagedown")},
    **{f"c-{key}": f"c-{key}" for key in "acduwx"},
    **{f"A-{key}": f"A-{key}" for key in ".;:x`dcsCoi"},
}


def load_helix_bindings() -> KeyBindings:
    """Create key bindings which pass keys to the Helix engine."""
    bindings = KeyBindings()

    def never(event: KeyPressEvent) -> bool:
        """Prevent the undo stack from being updated: we do that ourselves."""
        return False

    def bind(key: str, name: str) -> None:
        @bindings.add(key, filter=helix_command_mode, eager=True, save_before=never)
        def _press(event: KeyPressEvent) -> None:
            event.app.helix.press(name)

    for char in string.printable:
        if char == " " or not char.isspace():
            bind(char, char)
    for key, name in SPECIAL_KEYS.items():
        bind(key, name)

    # "f", "t" and "r" accept enter and tab, which otherwise keep their usual meaning
    for key, name in (("enter", "ret"), ("tab", "tab")):

        @bindings.add(key, filter=helix_waiting, eager=True, save_before=never)
        def _press_pending(event: KeyPressEvent, name: str = name) -> None:
            event.app.helix.press(name)

    @bindings.add(Keys.Any, filter=helix_command_mode, save_before=never)
    def _press_any(event: KeyPressEvent) -> None:
        """Handle characters which are not on a US keyboard, and ignore other keys."""
        if len(event.data) == 1 and event.data.isprintable():
            event.app.helix.press(event.data)

    @bindings.add("escape", filter=helix_insert_mode, eager=True, save_before=never)
    def _leave_insert(event: KeyPressEvent) -> None:
        event.app.helix.leave_insert()

    @bindings.add("escape", filter=helix_escapable, eager=True, save_before=never)
    def _escape(event: KeyPressEvent) -> None:
        event.app.helix.press("esc")

    # Pair quotes. Euporie does this for brackets, but not for quotes
    typing_code = insert_mode & buffer_has_focus & buffer_is_code & ~has_selection

    for quote in "\"'":

        @bindings.add(quote, filter=typing_code, save_before=if_no_repeat)
        def _quote(event: KeyPressEvent, quote: str = quote) -> None:
            buffer = event.current_buffer
            document = buffer.document
            left, right = type_quote(document.text_before_cursor, document.text_after_cursor, quote)
            if left:
                buffer.insert_text(left)
                if right:
                    buffer.insert_text(right, move_cursor=False)
            else:
                buffer.cursor_position += 1

    @Condition
    def between_quotes() -> bool:
        document = get_app().current_buffer.document
        return in_empty_quotes(document.text_before_cursor, document.text_after_cursor)

    @bindings.add("backspace", filter=typing_code & between_quotes)
    def _delete_quotes(event: KeyPressEvent) -> None:
        event.current_buffer.delete()
        event.current_buffer.delete_before_cursor()

    # Helix's own insert mode shortcuts, some of which would otherwise be surprising
    # (euporie uses Ctrl+W to close the file)
    def insert(key: str):
        return bindings.add(key, filter=helix_insert_mode, eager=True)

    @insert("c-w")
    def _delete_word(event: KeyPressEvent) -> None:
        get_cmd("backward-kill-word").key_handler(event)

    @insert("c-u")
    def _delete_to_start(event: KeyPressEvent) -> None:
        document = event.current_buffer.document
        before = document.current_line_before_cursor
        indent = len(before) - len(before.lstrip())
        event.current_buffer.delete_before_cursor((len(before) - indent) or len(before) or 1)

    @insert("c-k")
    def _delete_to_end(event: KeyPressEvent) -> None:
        after = event.current_buffer.document.current_line_after_cursor
        event.current_buffer.delete(len(after) or 1)

    @insert("c-d")
    def _delete_forward(event: KeyPressEvent) -> None:
        event.current_buffer.delete()

    return bindings
