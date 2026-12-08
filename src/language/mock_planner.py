"""İnternetsiz (LLM_MODE=mock) çalışırken LLM'in yerine geçen deterministik yanıtlar.

Komut, komut setinde (data/commands/commands.json) varsa o kaydın ``mock_llm`` alanı
kullanılır. ``verified`` modda kimlikler Türkçe atıflara çevrilir ("mug_1" -> "kırmızı kupa"),
``llm_only`` modda kimlikler olduğu gibi kalır. Komut setinde olmayan bir komut gelirse
açıklama sorusu döndürülür.

Dönen değer bir JSON METNİDİR; böylece mock modda da gerçek moddaki ayrıştırma ve şema
kontrolü kodu aynen çalışır.
"""

from __future__ import annotations

import json

from src.interfaces.schemas import SceneGraph
from src.language.commands import find_command
from src.language.lexicon import id_to_mention

UNKNOWN_COMMAND_QUESTION = (
    "Bu komutu anlayamadım (mock mod: komut test setinde yok). Biraz daha açık anlatır mısınız?"
)


def mock_plan_json(command: str, scene: SceneGraph, mode: str, scene_id: str | None = None) -> str:
    record = find_command(command, scene_id=scene_id) or find_command(command)
    if record is None:
        payload = {"command": command, "status": "needs_clarification",
                   "clarification_question": UNKNOWN_COMMAND_QUESTION, "steps": []}
        return json.dumps(payload, ensure_ascii=False)

    steps = []
    for step in record.mock_llm.steps:
        args = dict(step.args)
        if mode == "verified":
            args = {key: id_to_mention(value, scene) for key, value in args.items()}
        steps.append({"id": step.id, "action": step.action, "args": args})
    payload = {
        "command": command,
        "status": record.mock_llm.status,
        "clarification_question": record.mock_llm.clarification_question,
        "steps": steps,
    }
    return json.dumps(payload, ensure_ascii=False)
