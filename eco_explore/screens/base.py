"""Base class for the application's screens."""

from __future__ import annotations

from direct.showbase.DirectObject import DirectObject
from panda3d.core import NodePath

from ..ui import widgets as w


class Screen:
    name = "screen"
    uses_3d = True            # whether the screen renders its own 3D scene
    music: str | None = None
    ambient: str | None = None

    def __init__(self, app) -> None:
        self.app = app
        self.ui: NodePath = app.screen_ui.attachNewNode(f"{self.name}-ui")
        self.scene: NodePath = app.render.attachNewNode(f"{self.name}-scene")
        self.ui.hide()
        self.scene.hide()
        self.active = False
        self.events = DirectObject()   # per-screen event listeners (no clashes)

    # Lifecycle ------------------------------------------------------------
    def enter(self, **kwargs) -> None:
        self.active = True
        self.ui.show()
        self.scene.show()

    def exit(self) -> None:
        self.active = False
        self.ui.hide()
        self.scene.hide()

    def destroy(self) -> None:
        w.destroy_node(self.ui)
        self.scene.removeNode()

    # Events (overridden as needed) -----------------------------------------
    def update(self, dt: float) -> None:
        pass

    def on_resize(self) -> None:
        """Rebuild aspect-dependent layout (screens override as needed)."""
        pass

    def on_mouse_down(self, button: int) -> None:
        pass

    def on_mouse_up(self, button: int) -> None:
        pass

    def on_wheel(self, direction: int) -> None:
        pass

    def on_key(self, key: str) -> bool:
        """Return True if the key was handled."""
        return False

    def on_escape(self) -> bool:
        return False

    def help_lines(self) -> list[tuple[str, str]]:
        return []
