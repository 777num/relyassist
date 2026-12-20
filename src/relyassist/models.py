"""Public contracts shared by API, retrieval, tools and evaluation."""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Chunk(BaseModel):
    id: str
    title: str
    text: str
    source_url: str
    repo: str
    commit: str
    path: str
    package: str
    version_scope: str = ""
    snapshot_id: str
    heading: str = ""
    content_sha256: str = ""


class SearchHit(BaseModel):
    chunk: Chunk
    score: float
    rank: int = 0
    method: str = "bm25"
    explanation: dict[str, Any] = Field(default_factory=dict)


class ToolResult(BaseModel):
    """Adapted from RelyQuery's envelope; error codes belong to this application."""

    ok: bool
    data: dict[str, Any] | None = None
    error_code: str | None = None
    error: str | None = None
    retryable: bool = False

    @model_validator(mode="after")
    def consistent(self):
        if self.ok and (self.error or self.error_code):
            raise ValueError("Successful result cannot carry an error")
        if not self.ok and (not self.error or not self.error_code):
            raise ValueError("Failed result needs an error code and message")
        return self


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    message: str = Field(min_length=1, max_length=12000)
    thread_id: str | None = None
    project_id: str = Field(default="default", min_length=1, max_length=80, pattern=r"^[\w.-]+$")
    package: str | None = None
    version: str | None = None
    project_path: str | None = None
    retrieval_mode: Literal["bm25", "vector", "rrf", "hybrid"] = "hybrid"


class Citation(BaseModel):
    id: str
    chunk_id: str
    title: str
    source_url: str
    excerpt: str
    package: str
    version_scope: str
    snapshot_id: str


class ChatResponse(BaseModel):
    thread_id: str
    project_id: str
    run_id: str
    answer: str
    status: Literal["answered", "clarification", "refused", "error", "cancelled"]
    citations: list[Citation] = Field(default_factory=list)
    environment: dict[str, Any] = Field(default_factory=dict)
    usage: dict[str, Any] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
    tool_calls: int = 0
    model_calls: int = 0


class MemoryWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=80, pattern=r"^[\w.-]+$")
    value: str = Field(min_length=1, max_length=2000)
