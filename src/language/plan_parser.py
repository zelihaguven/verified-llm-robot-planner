"""LLM'in ham metin çıktısını ``Plan`` nesnesine çevirir ve kontrol eder.

İki seviyede kontrol yapılır:
1. Şema kontrolü: pydantic ``Plan`` modeli (src/interfaces/schemas.py, ortak sözleşme).
2. Biçim kontrolü (bu modüle özel, şemayı değiştirmez):
   - status/clarification_question/steps tutarlılığı
   - adım numaralarının 1, 2, 3, ... diye gitmesi
   - bilinen eylemlerde zorunlu argüman anahtarları (navigate/place -> target, ...)

Bilerek kontrol EDİLMEYEN şey: eylem adının bilinen 5 yetenekten biri olup olmadığı.
LLM'in uydurduğu bir yeteneği (ör. "lift") yakalamak doğrulama katmanının işidir
(Kişi 4, issue türü ``not_capable``); burada reddedersek deneylerdeki
"geçersiz adım oranı" metriği yapay olarak düşer.
"""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from src.interfaces.schemas import Plan

KNOWN_ACTIONS: dict[str, str] = {
    "navigate": "target",
    "pick": "object",
    "place": "target",
    "open": "object",
    "close": "object",
}


class PlanParseError(ValueError):
    """Çıktı şemaya uymuyor. ``errors`` LLM'e geri gönderilecek okunur hata listesidir."""

    def __init__(self, errors: list[str]):
        super().__init__("; ".join(errors))
        self.errors = errors


_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def extract_json(text: str) -> Any:
    """Metinden ilk JSON nesnesini çıkarır (kod bloğu ve ön/son açıklamaları tolere eder)."""
    if text is None:
        raise PlanParseError(["Yanıt boş."])
    candidates: list[str] = [text.strip()]
    candidates += [m.strip() for m in _FENCE_RE.findall(text)]
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except (json.JSONDecodeError, TypeError):
            continue
    raise PlanParseError(["Yanıt geçerli bir JSON değil. Sadece tek bir JSON nesnesi döndür."])


def _normalize(data: dict[str, Any], command: str) -> dict[str, Any]:
    """LLM'in sık yaptığı küçük biçim hatalarını sessizce düzeltir."""
    data = dict(data)
    data["command"] = command  # komut alanı her zaman kullanıcının asıl komutu olsun
    if isinstance(data.get("status"), str):
        data["status"] = data["status"].strip().lower()
    question = data.get("clarification_question")
    if isinstance(question, str) and not question.strip():
        data["clarification_question"] = None
    if data.get("steps") is None:
        data["steps"] = []
    steps = data.get("steps")
    if isinstance(steps, list):
        fixed = []
        for step in steps:
            if isinstance(step, dict):
                step = dict(step)
                if isinstance(step.get("action"), str):
                    step["action"] = step["action"].strip().lower()
                args = step.get("args")
                if isinstance(args, dict):
                    # Sayı/boolean gibi değerleri metne çevir (şema dict[str, str] ister).
                    step["args"] = {str(k): (v if isinstance(v, str) else json.dumps(v, ensure_ascii=False))
                                    for k, v in args.items() if v is not None}
            fixed.append(step)
        data["steps"] = fixed
    return data


def check_plan(plan: Plan) -> list[str]:
    """Şemanın ötesindeki biçim kurallarını kontrol eder; hata listesi döndürür."""
    errors: list[str] = []
    if plan.status == "needs_clarification":
        if not plan.clarification_question:
            errors.append('status "needs_clarification" iken "clarification_question" dolu olmalı.')
        if plan.steps:
            errors.append('status "needs_clarification" iken "steps" boş liste olmalı.')
    else:  # ok
        if plan.clarification_question:
            errors.append('status "ok" iken "clarification_question" null olmalı.')
        if not plan.steps:
            errors.append('status "ok" iken en az bir adım olmalı.')

    for index, step in enumerate(plan.steps, start=1):
        if step.id != index:
            errors.append(f"Adım numaraları 1'den başlayıp birer artmalı; {index}. adımın id'si {step.id}.")
        if not step.action:
            errors.append(f"Adım {step.id}: 'action' boş olamaz.")
        required = KNOWN_ACTIONS.get(step.action)
        if required and not step.args.get(required, "").strip():
            errors.append(f'Adım {step.id} ({step.action}): args içinde "{required}" anahtarı olmalı.')
    return errors


def parse_plan(text: str, command: str) -> Plan:
    """Ham LLM metnini doğrulanmış ``Plan`` nesnesine çevirir; uymazsa PlanParseError."""
    data = extract_json(text)
    if isinstance(data, list) and len(data) == 1 and isinstance(data[0], dict):
        data = data[0]
    if not isinstance(data, dict):
        raise PlanParseError(["Kök öğe bir JSON nesnesi ({...}) olmalı."])
    data = _normalize(data, command)
    try:
        plan = Plan.model_validate(data)
    except ValidationError as exc:
        errors = []
        for err in exc.errors():
            location = ".".join(str(part) for part in err["loc"]) or "(kök)"
            errors.append(f"{location}: {err['msg']}")
        raise PlanParseError(errors) from exc
    problems = check_plan(plan)
    if problems:
        raise PlanParseError(problems)
    return plan
