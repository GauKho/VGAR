"""Trusted host configuration, never accepted as model/tool arguments."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PolicyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    source_root: str
    repo_root: str
    runtime_root: str
    worker_python: str
    mcp_python: str
    model_path: str
    adapter_path: str
    graph_cache_database: str | None = None
    model_id: str = "Qwen/Qwen3-1.7B"
    model_revision: str
    adapter_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    use_adapter: bool = True
    policy_profile: Literal["retrieval-v2", "humanpatch-selection-v1", "bounded-tools-v1", "bounded-tools-v2", "xlam-tools-v1"] = "retrieval-v2"
    adapter_label: str = Field(default="toucan", pattern=r"^[a-z0-9_\-]{1,60}$")
    choice_candidates: int = Field(default=8, ge=2, le=16)
    handoff_required_level: Literal["file", "function"] = "function"
    max_calls: int = Field(default=8, ge=1, le=20)
    max_turns: int = Field(default=12, ge=1, le=30)
    context_tokens: int = Field(default=8192, ge=2048, le=16384)
    max_new_tokens: int = Field(default=384, ge=64, le=1024)
    max_seconds: int = Field(default=300, ge=5, le=900)
    tool_timeout: int = Field(default=45, ge=1, le=120)
    observation_bytes: int = Field(default=8000, ge=1000, le=16000)
    seed: int = 41

    @classmethod
    def load(cls, path: str | Path) -> "PolicyConfig":
        cfg = cls.model_validate(json.loads(Path(path).read_text(encoding="utf-8-sig")))
        for name in ("source_root", "repo_root", "runtime_root", "worker_python", "mcp_python",
                     "model_path", "adapter_path"):
            if not Path(getattr(cfg, name)).is_absolute():
                raise ValueError(f"{name} must be an absolute host path")
        if cfg.graph_cache_database is not None and not Path(cfg.graph_cache_database).is_absolute():
            raise ValueError('graph_cache_database must be an absolute host path')
        return cfg

    def check_runtime(self) -> None:
        from vgar.mcp.proposal.locking import no_links
        for value in (self.repo_root, self.source_root):
            if not no_links(Path(value)).is_dir():
                raise ValueError("Host source/repository root is missing")
        runtime = no_links(Path(self.runtime_root))
        if runtime.resolve().is_relative_to(Path(self.repo_root).resolve()):
            raise ValueError("Runtime/logs must be outside the leased repository")
        if self.graph_cache_database is not None:
            database=no_links(Path(self.graph_cache_database)).resolve()
            if not database.is_relative_to(runtime.resolve()):
                raise ValueError('Graph cache must remain inside this profile runtime')


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
