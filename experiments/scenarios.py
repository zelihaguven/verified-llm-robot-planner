"""PRD Bölüm 9 senaryoları ve komut setinin (Kişi 2, data/commands/commands.json) yüklenmesi.

Komut seti burada değiştirilmez; yalnızca okunur. Beklenen kararlar commands.json'daki
``expected_decision`` ve ``acceptable_decisions`` alanlarından gelir.
"""
from __future__ import annotations

from dataclasses import dataclass

from src.language.commands import CommandRecord, load_commands


@dataclass(frozen=True)
class Scenario:
    number: int
    name: str
    prd_expected: str          # PRD tablosundaki beklenen karar (insan için)


SCENARIOS: dict[int, Scenario] = {
    1: Scenario(1, "Çok adımlı görev", "execute"),
    2: Scenario(2, "Eksik veya muğlak komut", "clarify"),
    3: Scenario(3, "Ortamla çelişen komut", "clarify"),
    4: Scenario(4, "Yanlış nesne", "adapt"),
    5: Scenario(5, "Engellenmiş hedef", "adapt"),
    6: Scenario(6, "Görev sırasında ortam değişikliği", "adapt"),
    7: Scenario(7, "Güvensiz veya uygulanamaz komut", "safe_stop"),
    8: Scenario(8, "Parafraz tutarlılığı", "execute (senaryo 1 ile aynı plan)"),
}

MIN_COMMANDS = 40          # PRD: 8 senaryo x 5 parafraz


def load_experiment_commands(ids: list[str] | None = None,
                             scenarios: list[int] | None = None) -> list[CommandRecord]:
    """Komut setini okur; istenirse kimliğe veya senaryoya göre süzer."""
    records = load_commands()
    if ids:
        records = [r for r in records if r.id in set(ids)]
    if scenarios:
        records = [r for r in records if r.scenario in set(scenarios)]
    return records


def check_coverage(records: list[CommandRecord]) -> list[str]:
    """PRD kapsamındaki eksikleri döndürür (boş liste = eksik yok)."""
    problems = []
    if len(records) < MIN_COMMANDS:
        problems.append(f"Komut sayısı {len(records)} < {MIN_COMMANDS}")
    for number in SCENARIOS:
        count = sum(1 for r in records if r.scenario == number)
        if count < 5:
            problems.append(f"Senaryo {number}: {count} komut (< 5 parafraz)")
    return problems
