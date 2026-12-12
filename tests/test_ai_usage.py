"""Unit and API tests for modules/ai_usage."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from core.app import create_app
from core.module_api import ModuleManifest
from modules.agent_session_manager.models import SessionSummary
from modules.agent_session_manager.providers.base import ProviderAdapter
from modules.ai_usage import module as usage_mod


class _FakeProvider(ProviderAdapter):
    def __init__(self, name: str, items: list[SessionSummary]) -> None:
        self.name = name  # type: ignore[assignment]
        self._items = items

    def list_sessions(self, include_archived: bool = False, include_temp: bool = False) -> list[SessionSummary]:
        return list(self._items)

    def get_session(self, session_id: str):  # pragma: no cover
        raise NotImplementedError

    def delete_session(self, session_id: str, permanent: bool = False):  # pragma: no cover
        raise NotImplementedError


def test_usage_aggregation_and_export() -> None:
    now = datetime.now(timezone.utc)
    recent = (now - timedelta(hours=2)).isoformat()
    old = (now - timedelta(days=45)).isoformat()

    p1 = _FakeProvider(
        "claude",
        [
            SessionSummary(id="s1", provider="claude", title="Fix ORM", project="odoo", updated_at=recent, size_bytes=2048, message_count=12, status="active"),
            SessionSummary(id="s2", provider="claude", title="Old", project="odoo", updated_at=old, size_bytes=1024, message_count=5, status="idle"),
        ],
    )
    p2 = _FakeProvider(
        "gemini",
        [
            SessionSummary(id="s3", provider="gemini", title="Audit", project="kush", updated_at=recent, size_bytes=512, message_count=4, status="idle"),
        ],
    )

    manifest = ModuleManifest(
        id="ai_usage",
        title="Usage",
        static_dir=usage_mod.MODULE.static_dir,
        nav_tabs=usage_mod.MODULE.nav_tabs,
        build_router=lambda: usage_mod.build_router(providers=[p1, p2]),
        order=50,
    )
    app = create_app(modules=[manifest])
    client = TestClient(app)

    r30 = client.get("/api/usage?days=30")
    assert r30.status_code == 200
    d30 = r30.json()
    assert d30["totals"]["sessions"] == 2
    assert d30["totals"]["messages"] == 16
    assert d30["totals"]["top_provider"] == "claude"

    r_all = client.get("/api/usage?days=0")
    assert r_all.status_code == 200
    assert r_all.json()["totals"]["sessions"] == 3

    csv_res = client.get("/api/usage/export?days=30&format=csv")
    assert csv_res.status_code == 200
    assert "provider,claude,1,12,2048" in csv_res.text

    bad_res = client.get("/api/usage/export?format=xml")
    assert bad_res.status_code == 400
