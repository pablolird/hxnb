"""The hxnb application: euporie's notebook editor with Helix editing."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from euporie.core.app.current import get_app
from euporie.core.commands import add_cmd, get_cmd
from euporie.core.config import Config
from euporie.core.filters import has_dialog
from euporie.core.key_binding.registry import BINDINGS, register_bindings
from euporie.core.widgets.inputs import KernelInput
from euporie.core.widgets.menu import MenuBar
from euporie.notebook import app as notebook_app
from euporie.notebook.app import NotebookApp
from euporie.notebook.tabs.edit import EditorTab
from euporie.notebook.tabs.notebook import Notebook
from prompt_toolkit.filters import Condition, buffer_has_focus
from prompt_toolkit.key_binding.key_bindings import merge_key_bindings

from hxnb.helix import Helix, HelixMode, load_helix_bindings, open_menu, register_buffer

if TYPE_CHECKING:
    from prompt_toolkit.enums import EditingMode

log = logging.getLogger(__name__)

MENUS = {
    "f": "File",
    "e": "Edit",
    "r": "Run",
    "k": "Kernel",
    "t": "Tabs",
    "s": "Settings",
    "h": "Help",
}


# ------------------------------------------------------------------------ Configuration


class HxConfig(Config):
    """Configuration which builds on the settings for ``euporie-notebook``.

    Settings are read from the ``notebook`` section of euporie's configuration file, then
    from the ``hxnb`` section. Changes are only ever saved to the ``hxnb`` section, so
    ``euporie-notebook`` is not affected by using this app.
    """

    def _load_user(self, prefix: str | None = None) -> dict[str, Any]:
        """Load settings from the configuration file."""
        if prefix != "hxnb":
            return super()._load_user(prefix)
        inherited = super()._load_user("notebook")
        # The edit mode for euporie-notebook can never be "helix"
        inherited.pop("edit_mode", None)
        return {**inherited, **super()._load_user("hxnb")}


def _add_helix_edit_mode() -> None:
    """Add Helix to the choices for the edit mode setting."""
    setting = Config._settings["edit_mode"]
    setting._choices = ["helix", "micro", "emacs", "vi"]
    setting.__dict__.pop("choices", None)
    setting.default = setting._value = "helix"


# ------------------------------------------------------------------------- Application


class HxApp(NotebookApp):
    """Helix notebook app.

    Edit and run Jupyter notebooks in the terminal, using Helix key-bindings.
    """

    name = "hxnb"
    menu_bar: MenuBar | None = None

    def __init__(self, **kwargs: Any) -> None:
        """Create a new application."""
        self.helix = Helix(self)
        kwargs.setdefault("title", "hxnb")
        super().__init__(**kwargs)

    @property
    def helix_enabled(self) -> bool:
        """Determine if Helix is the selected edit mode."""
        return self._editing_mode is HelixMode.HELIX

    @property
    def editing_mode(self) -> EditingMode:
        """The editing mode which applies to the focused control.

        Helix's insert mode uses euporie's default mode, which provides completion,
        automatic brackets, and so on. So do inputs like the search bar and dialogs.
        """
        if self.helix_enabled:
            if self.helix.mode in ("NOR", "SEL"):
                return HelixMode.HELIX  # type: ignore [return-value]
            from euporie.core.app.app import ExtraEditingMode

            return ExtraEditingMode.MICRO  # type: ignore [return-value]
        return self._editing_mode

    @editing_mode.setter
    def editing_mode(self, value: EditingMode) -> None:
        self._editing_mode = value

    def get_edit_mode(self) -> EditingMode:
        """Return the configured editing mode."""
        if self.config.edit_mode == "helix":
            return HelixMode.HELIX  # type: ignore [return-value]
        return super().get_edit_mode()

    def update_edit_mode(self, setting: Any = None) -> None:
        """Respond to the edit mode setting being changed."""
        self.helix.reset()
        super().update_edit_mode(setting)

    def load_key_bindings(self) -> None:
        """Load the application's key bindings."""
        super().load_key_bindings()
        self.key_bindings = merge_key_bindings([self.key_bindings, load_helix_bindings()])


# ------------------------------------------------------------------- Changes to euporie
#
# These are the only places where euporie's own behaviour is altered.


def _patch_euporie() -> None:
    """Teach euporie's widgets about Helix mode."""
    # Keep track of which inputs should use Helix keys
    input_init = KernelInput.__init__

    def __init__(self: KernelInput, kernel_tab: Any, *args: Any, **kwargs: Any) -> None:
        input_init(self, kernel_tab, *args, **kwargs)
        if isinstance(kernel_tab, (Notebook, EditorTab)):
            register_buffer(self.buffer)

    KernelInput.__init__ = __init__  # type: ignore [method-assign]

    # Entering a cell always starts in normal mode
    exit_edit_mode = Notebook.exit_edit_mode

    def _exit_edit_mode(self: Notebook) -> None:
        if isinstance(self.app, HxApp):
            self.app.helix.reset()
            # The selection is only meaningful while editing
            self.cell.input_box.buffer.selection_state = None
        exit_edit_mode(self)

    Notebook.exit_edit_mode = _exit_edit_mode  # type: ignore [method-assign]

    # Show the mode in the status bar
    notebook_mode = Notebook.mode

    def _mode(self: Notebook) -> str:
        if isinstance(self.app, HxApp) and self.app.helix_enabled:
            return self.app.helix.status
        return notebook_mode(self)

    Notebook.mode = _mode  # type: ignore [method-assign]

    editor_status = EditorTab.__pt_status__

    def _status(self: EditorTab) -> Any:
        fields = editor_status(self)
        if fields and self.loaded and isinstance(self.app, HxApp) and self.app.helix_enabled:
            return ([self.app.helix.status, *fields[0][1:]], fields[1])
        return fields

    EditorTab.__pt_status__ = _status  # type: ignore [method-assign]

    # Make searches move between cells
    command = get_cmd("accept-search")
    accept_search = command.handler

    def _accept_search() -> None:
        app = get_app()
        if not (isinstance(app, HxApp) and app.helix_enabled and app.helix.accept_search()):
            accept_search()

    command.handler = _accept_search

    # Keep a reference to the menu bar, so we know when it is in use
    def _menu_bar(app: HxApp, **kwargs: Any) -> MenuBar:
        app.menu_bar = MenuBar(app=app, **kwargs)
        return app.menu_bar

    notebook_app.MenuBar = _menu_bar  # type: ignore [misc, assignment]


# ---------------------------------------------------------------------------- Commands


@Condition
def menu_has_focus() -> bool:
    """Determine if a menu is open."""
    menu = getattr(get_app(), "menu_bar", None)
    return menu is not None and bool(menu.focused())


navigating = ~buffer_has_focus & ~has_dialog & ~menu_has_focus


@add_cmd(filter=navigating, hidden=True)
def _go_to_next_file() -> None:
    """Switch to the next open file."""
    get_app().tab_idx += 1


@add_cmd(filter=navigating, hidden=True)
def _go_to_previous_file() -> None:
    """Switch to the previous open file."""
    get_app().tab_idx -= 1


@Condition
def _cell_selected() -> bool:
    """Determine if a cell is selected, but is not being edited."""
    app = get_app()
    if not isinstance(tab := app.tab, Notebook) or not hasattr(tab, "page"):
        return False
    return app.layout.current_control is tab.cell.control.content


def _add_menu_commands() -> dict[str, Any]:
    """Add a command for opening each menu, returning their key bindings."""
    bindings = {}
    for letter, title in MENUS.items():

        def _open(letter: str = letter) -> None:
            open_menu(letter)

        name = f"open-{title.lower()}-menu"
        add_cmd(
            name=name,
            title=f"Open {title} menu",
            description=f"Open the {title} menu.",
            filter=_cell_selected & navigating,
        )(_open)
        bindings[name] = (" ", letter)
    return bindings


def _set_key_bindings() -> None:
    """Change euporie's default key bindings."""
    register_bindings(
        {
            "euporie.core.app.app:BaseApp": {
                "go-to-next-file": "J",
                "go-to-previous-file": "K",
                **_add_menu_commands(),
            }
        }
    )
    # These used "J" and "K" as well as shift and the arrow keys
    notebook = BINDINGS["euporie.notebook.tabs.notebook:Notebook"]
    notebook["extend-cell-selection-down"] = "s-down"
    notebook["extend-cell-selection-up"] = "s-up"


_add_helix_edit_mode()
_patch_euporie()
_set_key_bindings()
HxApp.config = HxConfig(
    app="hxnb",
    _help=HxApp.__doc__ or "",
    **{**HxApp._config_defaults, "external_editor": "hx"},
)
