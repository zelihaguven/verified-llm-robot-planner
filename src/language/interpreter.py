"""Komut + sahne -> Plan (Kişi 2, PRD Bölüm 6 ve 7).

İki mod vardır:

* ``verified`` (varsayılan, önerilen sistem): Plan adımlarında nesne/konumlar Türkçe
  doğal dil atıflarıdır ("kırmızı kupa"). Plan -> grounding (Kişi 3) -> doğrulama (Kişi 4)
  -> Behavior Tree (Kişi 1).
* ``llm_only`` ("sadece LLM" deney koşulu): LLM sahne kimliklerini görür ve doğrudan
  kimlik kullanır; plan doğrulamasız olarak Behavior Tree'ye verilebilir.

Akış: prompt oluştur -> LLM -> JSON ayrıştır + şema kontrolü -> hata varsa hataları LLM'e
geri gönderip düzelttir (en fazla ``max_repairs`` kez) -> Plan.

Örnek:
>>> from src.language import CommandInterpreter
>>> interp = CommandInterpreter(mode="llm_only")
>>> plan = interp.interpret("Kupayı getir", scene_graph)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Literal

from src.common.llm_client import LLMClient, get_client
from src.interfaces.schemas import Plan, SceneGraph
from src.language.mock_planner import mock_plan_json
from src.language.plan_parser import PlanParseError, parse_plan
from src.language.scene_summary import summarize_scene

PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
Mode = Literal["verified", "llm_only"]
MODES: tuple[str, ...] = ("verified", "llm_only")


@lru_cache(maxsize=None)
def load_prompt(name: str) -> str:
    return (PROMPTS_DIR / f"{name}.txt").read_text(encoding="utf-8").strip()


def build_system_prompt(mode: Mode) -> str:
    return load_prompt("system_common") + "\n\n" + load_prompt(f"reference_{mode}")


def build_user_prompt(command: str, scene_text: str) -> str:
    return load_prompt("user").replace("<<SCENE>>", scene_text).replace("<<COMMAND>>", command)


def build_repair_prompt(command: str, scene_text: str, previous: str, errors: list[str]) -> str:
    return (
        load_prompt("repair")
        .replace("<<PREVIOUS>>", previous.strip()[:4000])
        .replace("<<ERRORS>>", "\n".join(f"- {e}" for e in errors))
        .replace("<<SCENE>>", scene_text)
        .replace("<<COMMAND>>", command)
    )


@dataclass
class InterpretTrace:
    """Bir yorumlama denemesinin kaydı (deneyler ve hata analizi için)."""

    command: str
    mode: str
    plan: Plan | None = None
    raw_responses: list[str] = field(default_factory=list)
    errors: list[list[str]] = field(default_factory=list)

    @property
    def attempts(self) -> int:
        return len(self.raw_responses)

    @property
    def repairs(self) -> int:
        return max(0, self.attempts - 1)

    @property
    def schema_valid(self) -> bool:
        return self.plan is not None

    def to_dict(self) -> dict:
        return {
            "command": self.command,
            "mode": self.mode,
            "schema_valid": self.schema_valid,
            "attempts": self.attempts,
            "repairs": self.repairs,
            "errors": self.errors,
            "raw_responses": self.raw_responses,
            "plan": self.plan.model_dump() if self.plan else None,
        }


class PlanGenerationError(RuntimeError):
    """Tüm düzeltme denemelerine rağmen şemaya uyan plan üretilemedi."""

    def __init__(self, trace: InterpretTrace):
        last = trace.errors[-1] if trace.errors else []
        super().__init__(f"Şemaya uyan plan üretilemedi ({trace.attempts} deneme): {'; '.join(last)}")
        self.trace = trace


class CommandInterpreter:
    def __init__(
        self,
        client: LLMClient | None = None,
        mode: Mode = "verified",
        max_repairs: int = 2,
        temperature: float = 0.0,
        model: str | None = None,
    ) -> None:
        if mode not in MODES:
            raise ValueError(f"mode {MODES} içinden olmalı, gelen: {mode!r}")
        self.client = client or get_client()
        self.mode: Mode = mode
        self.max_repairs = max_repairs
        self.temperature = temperature
        self.model = model

    def interpret_with_trace(self, command: str, scene: SceneGraph | dict,
                             scene_id: str | None = None) -> InterpretTrace:
        """Plan üretir; başarısız olsa bile hata fırlatmaz, ``trace.plan`` None olur."""
        if not isinstance(scene, SceneGraph):
            scene = SceneGraph.model_validate(scene)
        command = command.strip()
        trace = InterpretTrace(command=command, mode=self.mode)
        scene_text = summarize_scene(scene, with_ids=(self.mode == "llm_only"))
        system = build_system_prompt(self.mode)
        prompt = build_user_prompt(command, scene_text)
        mock = mock_plan_json(command, scene, self.mode, scene_id) if self.client.mode == "mock" else None

        for _attempt in range(self.max_repairs + 1):
            raw = self.client.generate(
                prompt,
                system=system,
                temperature=self.temperature,
                json_mode=True,
                model=self.model,
                mock_response=mock,
            )
            trace.raw_responses.append(raw)
            try:
                trace.plan = parse_plan(raw, command)
                return trace
            except PlanParseError as exc:
                trace.errors.append(exc.errors)
                prompt = build_repair_prompt(command, scene_text, raw, exc.errors)
        return trace

    def interpret(self, command: str, scene: SceneGraph | dict, scene_id: str | None = None) -> Plan:
        """Plan döndürür; şemaya uyan plan üretilemezse PlanGenerationError fırlatır."""
        trace = self.interpret_with_trace(command, scene, scene_id)
        if trace.plan is None:
            raise PlanGenerationError(trace)
        return trace.plan


def interpret(command: str, scene: SceneGraph | dict, mode: Mode = "verified",
              client: LLMClient | None = None, scene_id: str | None = None) -> Plan:
    """Kısayol: ``CommandInterpreter(client, mode).interpret(command, scene)``."""
    return CommandInterpreter(client=client, mode=mode).interpret(command, scene, scene_id)
