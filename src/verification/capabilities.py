"""Yetenek modelinin (capabilities.yaml) okunması ve şema kontrolü.

YAML dosyası Pydantic modellerine çevrilir; böylece yazım hatası olan bir ön koşul veya
bilinmeyen bir issue türü, doğrulayıcı çalışmadan önce açık bir hata ile yakalanır.

Kullanım:
    from src.verification.capabilities import load_capabilities
    model = load_capabilities()
    model.capabilities["pick"].preconditions[0].check   # "object_exists"
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

CAPABILITIES_PATH = Path(__file__).resolve().parent / "capabilities.yaml"

# schemas.IssueType ile aynı değerler; şema değiştirilmeden burada tekrar listelenir.
IssueTypeName = Literal[
    "object_not_found", "ambiguous_reference", "precondition_failed", "unsafe", "not_capable",
]
ArgKind = Literal["object", "location"]


class Precondition(BaseModel):
    check: str
    arg: str
    issue: IssueTypeName
    repair: str | None = None
    sim_reason: str | None = None
    text: str = ""


class Effect(BaseModel):
    effect: str
    arg: str | None = None
    value: bool | None = None


class Capability(BaseModel):
    description: str = ""
    args: dict[str, ArgKind]
    preconditions: list[Precondition] = Field(default_factory=list)
    effects: list[Effect] = Field(default_factory=list)

    @model_validator(mode="after")
    def _args_are_declared(self) -> "Capability":
        for item in [*self.preconditions, *self.effects]:
            if item.arg is not None and item.arg not in self.args:
                raise ValueError(f"'{item.arg}' argümanı args içinde tanımlı değil")
        return self


class ObjectMatcher(BaseModel):
    any_property: list[str] = Field(default_factory=list)
    any_type: list[str] = Field(default_factory=list)


class SafetyRule(BaseModel):
    id: str
    description: str
    action: str
    carried: ObjectMatcher
    surface: ObjectMatcher


class SafetyConfig(BaseModel):
    rules: list[SafetyRule] = Field(default_factory=list)


class FailureReason(BaseModel):
    issue: IssueTypeName
    recoverable: bool
    text: str = ""


class CapabilityModel(BaseModel):
    version: int
    capabilities: dict[str, Capability]
    safety: SafetyConfig = Field(default_factory=SafetyConfig)
    failure_reasons: dict[str, FailureReason] = Field(default_factory=dict)

    def supports(self, action: str) -> bool:
        return action in self.capabilities


def load_capabilities_from(path: Path) -> CapabilityModel:
    """Verilen YAML dosyasını okur ve doğrular."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return CapabilityModel.model_validate(data)


@lru_cache(maxsize=1)
def load_capabilities() -> CapabilityModel:
    """Varsayılan capabilities.yaml dosyasını bir kez okur (sonraki çağrılar önbellekten)."""
    return load_capabilities_from(CAPABILITIES_PATH)
