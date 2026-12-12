"""Shared session provider singletons so caches are reused across modules."""

from __future__ import annotations

from functools import lru_cache

from modules.agent_session_manager.providers.agy import AgyProvider
from modules.agent_session_manager.providers.base import ProviderAdapter
from modules.agent_session_manager.providers.claude import ClaudeProvider
from modules.agent_session_manager.providers.gemini import GeminiProvider


@lru_cache(maxsize=1)
def get_shared_providers() -> tuple[ProviderAdapter, ...]:
    """Return cached provider singletons for Claude, Gemini, and Agy."""
    return (ClaudeProvider(), GeminiProvider(), AgyProvider())
