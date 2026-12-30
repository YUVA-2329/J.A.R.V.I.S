"""User settings with validation. Nothing here can weaken approvals."""
from __future__ import annotations

import ipaddress
from typing import Any, Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .db import Database
from .errors import JarvisError
from .security.redact import set_terms

MODELS = {  # stable models named by Google's documentation, December 2026 + local Ollama models
    "gemini-3.8-flash": "Gemini 3.8 Flash, best answers",
    "gemini-3.5-flash-lite": "Gemini 3.5 Flash-Lite, quicker and cheaper",
    "ollama:qwen3.5:4b": "Ollama: Qwen 3.5 (4B, local)",
    "ollama:phi4-mini": "Ollama: Phi-4 Mini (local)",
}
EMBEDDING_MODELS = {
    "ollama:qwen3-embedding:0.6b": "Ollama: Qwen3 Embedding (0.6B, local)",
}
Mode = Literal["normal", "dry_run", "guide", "background", "controlled"]


def is_loopback(url: str) -> bool:
    host = (urlsplit(url).hostname or "").lower()
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)

    model: str = Field("gemini-3.8-flash", pattern=r"^(gemini-[a-z0-9.-]{1,60}|ollama:[a-z0-9._:-]{1,80})$")
    planner_model: str = Field("", pattern=r"^(gemini-[a-z0-9.-]{1,60}|ollama:[a-z0-9._:-]{1,80})?$")
    embedding_model: str = Field("ollama:qwen3-embedding:0.6b", pattern=r"^(ollama:[a-z0-9._:-]{1,80})?$")
    max_tokens: int = Field(1200, ge=64, le=8192)
    temperature: float = Field(0.3, ge=0, le=2)
    timeout: int = Field(60, ge=5, le=300)
    sensitive_terms: list[str] = Field(default_factory=list, max_length=100)
    mode: Mode = "normal"
    # voice
    muted: bool = False
    speak_replies: bool = True
    voice: str = Field("", max_length=300)
    rate: int = Field(0, ge=-10, le=10)
    microphone: str = Field("", max_length=300)
    stt_model: Literal["tiny.en", "base.en", "small.en", "base", "small"] = "base.en"
    wake_enabled: bool = False
    wake_threshold: float = Field(0.5, ge=0.1, le=0.95)
    review_transcript: bool = True
    # OpenJarvis
    openjarvis_path: str = Field("", max_length=1000)

    @field_validator("sensitive_terms")
    @classmethod
    def _terms(cls, v: list[str]) -> list[str]:
        v = [t.strip()[:100] for t in v if t.strip()]
        if any(len(t) < 3 for t in v):
            raise ValueError("Each private word needs at least 3 characters")
        return list(dict.fromkeys(v))


class SettingsStore:
    def __init__(self, db: Database):
        self._db = db
        set_terms(self.get().sensitive_terms)

    def get(self) -> Settings:
        raw = {k: v for k, v in self._db.get("settings", {}).items() if k in Settings.model_fields}
        try:
            return Settings(**raw)
        except ValidationError as e:  # a value from Part 1, such as a local model name, that no longer applies
            bad = {err["loc"][0] for err in e.errors() if err["loc"]}
            return Settings(**{k: v for k, v in raw.items() if k not in bad})

    def update(self, changes: dict[str, Any]) -> Settings:
        cur = self.get().model_dump()
        try:
            new = Settings(**{**cur, **changes})
        except ValidationError as e:
            err = e.errors()[0]
            raise JarvisError(f"{err['loc'][0] if err['loc'] else 'Setting'}: {err['msg'].removeprefix('Value error, ')}", "SETTING_INVALID")
        self._db.set("settings", new.model_dump())
        set_terms(new.sensitive_terms)
        return new
