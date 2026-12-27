"""Launch hxnb."""

from __future__ import annotations


def main() -> None:
    """Run the application."""
    # Importing this patches prompt_toolkit, so it has to come before anything else
    from euporie.core.layout import containers  # noqa: F401

    from hxnb.app import HxApp

    HxApp.launch()


if __name__ == "__main__":
    main()
