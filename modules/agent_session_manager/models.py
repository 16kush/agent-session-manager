from typing import Any, Literal
from pydantic import BaseModel, Field

ProviderName = Literal["claude", "gemini", "agy"]
SessionStatus = Literal["active", "idle", "archived"]


class MessagePreview(BaseModel):
    role: str
    text: str
    timestamp: str | None = None


class TimelineStep(BaseModel):
    step: int
    kind: str  # "user" | "tool" | "assistant"
    name: str
    detail: str = ""
    timestamp: str | None = None


class SessionSummary(BaseModel):
    id: str
    provider: ProviderName
    title: str
    project: str = ""
    project_path: str = ""
    updated_at: str = ""
    created_at: str = ""
    size_bytes: int = 0
    message_count: int | None = 0
    status: SessionStatus = "idle"
    pinned: bool = False
    tags: list[str] = Field(default_factory=list)
    storage_paths: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=lambda: ["preview", "delete"])
    resume_command: str = ""


class SessionDetail(SessionSummary):
    messages: list[MessagePreview] = Field(default_factory=list)
    timeline: list[TimelineStep] = Field(default_factory=list)
    extra: dict[str, Any] = Field(default_factory=dict)


class DeleteResult(BaseModel):
    id: str
    provider: ProviderName
    deleted: bool
    mode: Literal["trash", "permanent"]
    freed_bytes: int = 0
    message: str = ""


class CompactResult(BaseModel):
    id: str
    provider: ProviderName
    compacted: bool
    before_bytes: int = 0
    after_bytes: int = 0
    saved_bytes: int = 0
    message: str = ""


class BulkDeleteItem(BaseModel):
    provider: ProviderName
    id: str


class BulkDeleteRequest(BaseModel):
    items: list[BulkDeleteItem]
    permanent: bool = False


class BulkCompactRequest(BaseModel):
    items: list[BulkDeleteItem]


class UpdateSessionRequest(BaseModel):
    title: str | None = None
    archived: bool | None = None
    pinned: bool | None = None
    tags: list[str] | None = None
