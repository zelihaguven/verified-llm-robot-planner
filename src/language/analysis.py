"""Parafraz tutarlılığı ve plan karşılaştırma yardımcıları (4. hafta analizi, PRD Bölüm 9).

Metrik: "Senaryo 8'de aynı planı üreten ifadelerin yüzdesi". Planlar adım dizisi
(eylem + argümanlar) olarak karşılaştırılır; adım numarası ve komut metni yok sayılır.

Not: ``verified`` modda argümanlar Türkçe atıftır ("kırmızı fincan" ile "kırmızı kupa" farklı
sayılır). Daha adil karşılaştırma için ``llm_only`` planları veya grounding sonrası
(kimlikli) adımlar kullanılmalıdır.
"""

from __future__ import annotations

from collections import Counter
from typing import Iterable

from src.interfaces.schemas import Plan, PlanStep


def _norm_text(value: str) -> str:
    return " ".join(value.casefold().split())


def plan_signature(steps: Iterable[PlanStep]) -> tuple:
    """Planı karşılaştırılabilir bir demete çevirir."""
    return tuple(
        (step.action, tuple(sorted((k, _norm_text(v)) for k, v in step.args.items())))
        for step in steps
    )


def same_plan(a: Plan | list[PlanStep], b: Plan | list[PlanStep]) -> bool:
    steps_a = a.steps if isinstance(a, Plan) else a
    steps_b = b.steps if isinstance(b, Plan) else b
    return plan_signature(steps_a) == plan_signature(steps_b)


def paraphrase_consistency(plans: list[Plan]) -> dict:
    """En sık üretilen plana eşit planların oranı.

    Returns:
        {"n": ifade sayısı, "consistent": en sık plana uyan sayı, "ratio": oran,
         "distinct_plans": farklı plan sayısı, "majority_signature": en sık plan}
    """
    if not plans:
        return {"n": 0, "consistent": 0, "ratio": 0.0, "distinct_plans": 0, "majority_signature": None}
    signatures = [(p.status, plan_signature(p.steps)) for p in plans]
    counts = Counter(signatures)
    majority, count = counts.most_common(1)[0]
    return {
        "n": len(plans),
        "consistent": count,
        "ratio": count / len(plans),
        "distinct_plans": len(counts),
        "majority_signature": majority,
    }
