"""Test komut setinin (data/commands/commands.json) okunması.

Komut seti Kişi 2'nin teslimatıdır; Kişi 4 deney koşturucusunda bu modülü kullanabilir:

>>> from src.language.commands import load_commands
>>> cmds = load_commands()
>>> [c.id for c in cmds if c.scenario == 2]
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from src.interfaces.schemas import PlanStep

REPO_ROOT = Path(__file__).resolve().parents[2]
COMMANDS_PATH = REPO_ROOT / "data" / "commands" / "commands.json"

Decision = Literal["execute", "clarify", "adapt", "safe_stop"]


class MockLLMResponse(BaseModel):
    """LLM_MODE=mock iken dil katmanının döndüreceği yanıt (adımlar kimliklerle yazılır)."""

    status: Literal["ok", "needs_clarification"]
    clarification_question: str | None = None
    steps: list[PlanStep] = Field(default_factory=list)


class Perturbation(BaseModel):
    after_step: int
    object: str
    new_location: str
    description: str = ""


class CommandRecord(BaseModel):
    id: str
    scenario: int
    scenario_name: str
    scene_id: str
    command: str
    expected_decision: Decision
    acceptable_decisions: list[Decision]
    expected_steps: list[PlanStep] = Field(default_factory=list)
    mock_llm: MockLLMResponse
    paraphrase_group: str | None = None
    expected_question_about: str | None = None
    expected_issue: str | None = None
    perturbation: Perturbation | None = None
    expected_adapted_steps: list[PlanStep] | None = None
    note: str = ""


def load_commands(path: str | Path | None = None) -> list[CommandRecord]:
    data = json.loads(Path(path or COMMANDS_PATH).read_text(encoding="utf-8"))
    return [CommandRecord.model_validate(item) for item in data["commands"]]


def _norm(text: str) -> str:
    # lower() "I"yı "i" yapar; Türkçede küçük hâli "ı"dır
    return " ".join(text.replace("I", "ı").replace("İ", "i").casefold().split())


def find_command(command: str, scene_id: str | None = None,
                 records: list[CommandRecord] | None = None) -> CommandRecord | None:
    """Komut metnine (büyük/küçük harf ve boşluk farkı önemsiz) göre kaydı bulur."""
    target = _norm(command)
    for rec in records if records is not None else load_commands():
        if _norm(rec.command) == target and (scene_id is None or rec.scene_id == scene_id):
            return rec
    return None
