"""Live I/O Dashboard module: ModuleManifest for real-time inbound/outbound telemetry."""

from __future__ import annotations

from pathlib import Path

from core.module_api import ModuleManifest, NavTab

MODULE = ModuleManifest(
    id="live_io",
    title="Live I/O",
    about="The requests this console itself handles",
    app_id="system",
    app_title="System",
    app_order=30,
    static_dir=Path(__file__).resolve().parent / "static",
    nav_tabs=(NavTab(id="live_io", label="Live I/O", shortcut="", has_live_dot=True),),
    badge_counts=lambda: {"live_io": "ON"},
    order=70,
)
