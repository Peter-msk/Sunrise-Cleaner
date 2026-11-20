from __future__ import annotations

"""Small primitives for locally-owned ttk styles.

The application-wide theme owns only foundation defaults.  Feature and card
modules register their own style applier under a stable owner key so a local
layout edit cannot accidentally reuse a neighbouring menu's detailed style.
"""

from collections.abc import Callable
from tkinter import TclError


class StyleScope:
    """Generate collision-resistant ttk style names for one UI owner."""

    def __init__(self, owner: str) -> None:
        cleaned = "".join(char for char in str(owner) if char.isalnum())
        self.owner = cleaned or "Component"

    def name(self, role: str, widget_class: str) -> str:
        role_text = "".join(char for char in str(role) if char.isalnum()) or "Base"
        return f"Sunrise{self.owner}{role_text}.{widget_class}"


def register_style_owner(window, owner: str, applier: Callable[[], None]) -> None:
    """Register and immediately apply one component's style contract.

    The registry is per Tk root, not a module-global mutable list.  Repeated
    construction of the same dialog therefore replaces one owner entry rather
    than accumulating duplicate callbacks.
    """
    registry = getattr(window, "_sunrise_style_owners", None)
    if not isinstance(registry, dict):
        registry = {}
        setattr(window, "_sunrise_style_owners", registry)
    registry[str(owner)] = applier
    try:
        applier()
    except (TclError, RuntimeError):
        # A dialog can close between registration and style application.
        return


def refresh_style_owners(window) -> None:
    """Refresh registered local styles after a foundation color transition."""
    registry = getattr(window, "_sunrise_style_owners", {})
    if not isinstance(registry, dict):
        return
    for applier in tuple(registry.values()):
        try:
            applier()
        except (TclError, RuntimeError):
            continue
