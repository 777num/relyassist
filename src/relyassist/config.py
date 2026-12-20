"""Explicit configuration; credentials never appear in API configuration responses."""

import sys
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]


def signature_registration(project: Path) -> dict:
    """Use the application's interpreter. Never run Python from the inspected project."""
    return {
        "name": "local",
        "project": str(project.resolve(strict=True)),
        "command": sys.executable,
        "args": ["-I", "-B", "-m", "relyassist.signature_server", "--project", "{project}"],
        "tools": ["inspect_api_signature"],
    }


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RELYASSIST_", env_file=".env", extra="ignore")

    data_dir: Path = ROOT / ".relyassist"
    corpus_dir: Path = ROOT / "data" / "corpus"
    model_provider: Literal["extractive", "api"] = "extractive"
    model: str = "deepseek-flash"
    base_url: str = "https://api.deepseek.com/v1"
    api_key: str = Field(default="", repr=False)
    embedding_provider: str = "tfidf"
    embedding_model: str = "text-embedding-3-small"
    embedding_base_url: str = "https://api.openai.com/v1"
    embedding_api_key: str = Field(default="", repr=False)
    request_timeout: float = Field(default=60, gt=0, le=300)
    max_output_tokens: int = Field(default=4096, ge=256, le=16384)
    deepseek_thinking: bool = False
    max_tool_calls: int = Field(default=5, ge=1, le=20)
    max_model_calls: int = Field(default=4, ge=1, le=10)
    context_char_budget: int = 24000
    evidence_mode: Literal["full", "compact"] = "full"
    history_char_budget: int = 16000
    project_roots: str = ""
    tracerca_url: str = ""
    enable_mcp: bool = True
    # Operator-only config. Never accept executable paths or commands in a chat request.
    mcp_config: Path | None = None
    # Same-process chat avoids a fresh stdio server per turn. Never silently
    # switch readers on failure when the operator has selected MCP.
    dependency_transport: Literal["mcp", "local"] = "local"

    @property
    def database(self) -> Path:
        return self.data_dir / "app.sqlite3"

    def allowed_roots(self) -> list[Path]:
        roots = [Path(p).resolve() for p in self.project_roots.split(";") if p.strip()]
        return roots or [(ROOT / "data" / "project-fixtures").resolve()]

    def prepare(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
