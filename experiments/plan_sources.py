"""Deneylerde planın nereden geldiği. Her sonuç satırı kaynağın adını taşır.

* ``mock``     : LLMClient(mode="mock") + dil katmanı. Komut setindeki ``mock_llm`` yanıtları
                 (senaryo 4, 5, 7'de bilerek hatalı). GERÇEK LLM SONUCU DEĞİLDİR.
* ``recorded`` : Kişi 2'nin daha önce gerçek Gemini API ile kaydettiği planlar
                 (data/llm_plans/<mod>/<id>.json, model adı dosyada). Bu deneyde API'ye
                 YENİDEN çağrı yapılmaz; kayıtlar tekrar oynatılır. Her komut için tek kayıt
                 olduğundan 3 tekrar ve yeniden planlama aynı yanıtı kullanır.
* ``real``     : LLMClient(mode="real") ile canlı Gemini çağrısı (.env'de GEMINI_API_KEY).
                 temperature=0 ve llm_client önbelleği (cache/) kullanılır; aynı istek ikinci
                 kez API'ye gitmez.

Tüm LLM çağrıları src/common/llm_client.py üzerinden, dil katmanının CommandInterpreter'ı ile
yapılır; bu modül LLM'i doğrudan çağırmaz.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from src.common.llm_client import LLMClient
from src.interfaces import Plan, SceneGraph
from src.language import CommandInterpreter
from src.language.commands import CommandRecord

REPO_ROOT = Path(__file__).resolve().parents[1]
RECORDED_DIR = REPO_ROOT / "data" / "llm_plans"
MODES = ("llm_only", "verified")


@dataclass
class PlanOutcome:
    plan: Plan | None
    model: str
    error: str | None = None


class PlanSource(Protocol):
    name: str

    def plan(self, record: CommandRecord, scene: SceneGraph, mode: str, attempt: int) -> PlanOutcome: ...


class InterpreterPlanSource:
    """Dil katmanı üzerinden plan üretir (mock veya real LLMClient)."""

    def __init__(self, name: str, client: LLMClient):
        self.name = name
        self.client = client
        self._interpreters = {mode: CommandInterpreter(client=client, mode=mode) for mode in MODES}

    def plan(self, record: CommandRecord, scene: SceneGraph, mode: str, attempt: int) -> PlanOutcome:
        trace = self._interpreters[mode].interpret_with_trace(record.command, scene, scene_id=record.scene_id)
        error = None if trace.plan is not None else f"şemaya uyan plan yok: {trace.errors[-1] if trace.errors else '?'}"
        model = "mock" if self.client.mode == "mock" else self.client.model
        return PlanOutcome(plan=trace.plan, model=model, error=error)


class RecordedPlanSource:
    """data/llm_plans altındaki kayıtlı gerçek LLM planlarını tekrar oynatır."""

    name = "recorded"

    def __init__(self, directory: Path = RECORDED_DIR):
        self.directory = Path(directory)

    def plan(self, record: CommandRecord, scene: SceneGraph, mode: str, attempt: int) -> PlanOutcome:
        path = self.directory / mode / f"{record.id}.json"
        if not path.exists():
            return PlanOutcome(plan=None, model="?", error=f"kayıt yok: {path.name}")
        data = json.loads(path.read_text(encoding="utf-8"))
        model = f"{data.get('model', '?')} ({data.get('llm_mode', '?')}, kayıttan)"
        if data.get("plan") is None:
            return PlanOutcome(plan=None, model=model, error="kayıtlı yanıt şemaya uymuyor")
        return PlanOutcome(plan=Plan.model_validate(data["plan"]), model=model)


def make_source(name: str, model: str | None = None) -> PlanSource:
    if name == "mock":
        return InterpreterPlanSource("mock", LLMClient(mode="mock"))
    if name == "recorded":
        return RecordedPlanSource()
    if name == "real":
        return InterpreterPlanSource("real", LLMClient(mode="real", model=model))
    raise ValueError(f"Bilinmeyen plan kaynağı: {name}")
