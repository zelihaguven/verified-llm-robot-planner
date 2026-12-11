"""Bütün deneyleri tek komutla çalıştırır (PRD Bölüm 9, Kişi 4).

    python experiments/run_experiments.py                       # mock + recorded (internetsiz)
    python experiments/run_experiments.py --plans mock          # yalnızca mock
    python experiments/run_experiments.py --plans real          # canlı Gemini (.env: GEMINI_API_KEY)
    python experiments/run_experiments.py --plans real --model gemini-2.5-flash
    python experiments/run_experiments.py --ids s1_01 s7a_01 --repetitions 1

Her komut iki koşulda (A: sadece LLM, B: LLM + doğrulama) ve her koşul --repetitions kez
(varsayılan 3) çalıştırılır. LLM temperature=0 ile ve llm_client önbelleğiyle çağrılır.
Çıktılar results/experiments/<kaynak>/ altına yazılır; kaynak adı (mock / recorded / real)
dosya yolunda, CSV'nin plan_source ve model sütunlarında ve metadata.json'da açıkça yer alır.
Mock sonuçları gerçek LLM sonucu DEĞİLDİR.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:            # "python experiments/run_experiments.py" için
    sys.path.insert(0, str(REPO_ROOT))

from experiments import metrics, plots                                # noqa: E402
from experiments.plan_sources import make_source                      # noqa: E402
from experiments.runner import CONDITIONS, expected_goal, run_command  # noqa: E402
from experiments.scenarios import SCENARIOS, check_coverage, load_experiment_commands  # noqa: E402

RESULTS_DIR = REPO_ROOT / "results" / "experiments"
SOURCE_NOTES = {
    "mock": "MOCK: planlar data/commands/commands.json içindeki elle yazılmış mock_llm yanıtlarıdır "
            "(senaryo 4, 5 ve 7'de bilerek hatalı). Gerçek bir LLM'in başarımını GÖSTERMEZ; "
            "doğrulama katmanının bilinen LLM hatalarına tepkisini ölçer.",
    "recorded": "RECORDED: Kişi 2'nin daha önce gerçek Gemini API ile ürettiği ve data/llm_plans/ altına "
                "kaydettiği planlar tekrar oynatıldı. Bu çalıştırmada API'ye çağrı YAPILMADI. Her komut "
                "için tek kayıt olduğundan 3 tekrar ve yeniden planlama aynı yanıtı kullanır; tekrarlar "
                "LLM'in kararlılığını değil, doğrulama + yürütme hattının belirlenimciliğini gösterir.",
    "real": "REAL: Gemini API'ye canlı çağrı (temperature=0, llm_client önbelleği). 2. ve 3. tekrar "
            "önbellekten gelir.",
}


def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT,
                              capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return "?"


def write_csv(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0].keys()) if rows else []
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def repetition_fingerprints(rows: list[dict]) -> dict[int, str]:
    """Her tekrarın sonuçlarının özeti; hepsi aynıysa koşu belirlenimcidir."""
    ignore = {"repetition"}
    fingerprints = {}
    for rep in sorted({r["repetition"] for r in rows}):
        content = [{k: v for k, v in r.items() if k not in ignore} for r in rows if r["repetition"] == rep]
        blob = json.dumps(content, sort_keys=True, ensure_ascii=False, default=str)
        fingerprints[rep] = hashlib.sha256(blob.encode("utf-8")).hexdigest()[:16]
    return fingerprints


# --- Rapor dosyaları -------------------------------------------------------------------

def summary_rows(summary: dict) -> list[dict]:
    rows = []
    for key, name, _ in metrics.METRICS:
        row = {"metric": key, "description": name}
        for cond in CONDITIONS:
            r = summary.get(cond, {}).get(key)
            row[f"{cond}_numerator"] = r.numerator if r else ""
            row[f"{cond}_denominator"] = r.denominator if r else ""
            row[f"{cond}_value"] = "" if r is None or r.value is None else round(r.value, 4)
        rows.append(row)
    return rows


def markdown_summary(source: str, model: str, summary: dict, scenario_table: list[dict],
                     reps: int, n_commands: int, deterministic: bool) -> str:
    a, b = CONDITIONS
    lines = [f"# Deney sonuçları: kaynak = `{source}`", "",
             f"> {SOURCE_NOTES[source]}", "",
             f"- Model: `{model}`",
             f"- Komut sayısı: {n_commands}, koşul: 2, tekrar: {reps}, toplam koşu: {n_commands * 2 * reps}",
             f"- Tekrarlar arasında sonuçlar {'birebir aynı' if deterministic else 'FARKLI (bkz. metadata.json)'}", "",
             "## A ve B koşullarının karşılaştırması", "",
             f"| Metrik | {metrics.CONDITION_LABELS[a]} | {metrics.CONDITION_LABELS[b]} |", "|---|---|---|"]
    for key, name, _ in metrics.METRICS:
        lines.append(f"| {name} | {summary[a][key].text()} | {summary[b][key].text()} |")
    lines += ["", "Oranlar `pay/payda` ile verilmiştir; payda 0 ise \"tanımsız\" yazılır. Tanımlar: "
              "`experiments/metrics.py`.", "",
              "## Senaryo bazında", "",
              "| # | Senaryo | Koşul | Doğru karar | Yürütme başarısı | Plan başarısı | Engellendi | Güvensiz eylem | Kararlar |",
              "|---|---|---|---|---|---|---|---|---|"]
    for row in scenario_table:
        lines.append(f"| {row['scenario']} | {row['scenario_name']} | {metrics.CONDITION_LABELS[row['condition']]} | "
                     f"{row['correct_decision']} | {row['execution_success']} | {row['plan_success']} | "
                     f"{row['blocked']} | {row['unsafe_executed']} | {row['decisions']} |")
    return "\n".join(lines) + "\n"


def markdown_failures(source: str, failed: list[dict]) -> str:
    lines = [f"# Başarısız koşular ve hata analizi: kaynak = `{source}`", "",
             f"> {SOURCE_NOTES[source]}", ""]
    if not failed:
        return "\n".join(lines + ["Başarısız koşu yok.", ""])
    first_rep = [f for f in failed if int(f["repetition"]) == 1]
    lines += [f"Toplam {len(failed)} başarısız koşu ({len(first_rep)} tanesi 1. tekrarda). Aşağıdaki liste "
              "1. tekrarı gösterir; tüm tekrarlar `failed_runs.csv` içindedir.", "",
              "## Neden türüne göre", "", "| Koşul | Neden | Koşu (1. tekrar) |", "|---|---|---|"]
    kinds = Counter()
    for f in first_rep:
        for part in f["failure_summary"].split("; "):
            kinds[(f["condition"], part.split(" (")[0])] += 1
    for (cond, kind), n in sorted(kinds.items()):
        lines.append(f"| {metrics.CONDITION_LABELS[cond]} | {kind} | {n} |")
    lines += ["", "## Koşu listesi (1. tekrar)", "",
              "| Komut | Senaryo | Koşul | Karar (izi) | Sorun | Gerçekleşen beceriler |", "|---|---|---|---|---|---|"]
    for f in first_rep:
        calls = f["skill_calls"] or "-"
        lines.append(f"| {f['command_id']} | {f['scenario']} | {metrics.CONDITION_LABELS[f['condition']]} | "
                     f"{f['decision_trace']} | {f['failure_summary']} | `{calls}` |")
    return "\n".join(lines) + "\n"


def make_charts(out_dir: Path, source: str, summary: dict, scenario_table: list[dict]) -> list[Path]:
    labels = metrics.CONDITION_LABELS
    names = {"plan_success": "Plan başarısı", "execution_success": "Yürütme başarısı",
             "correct_decision": "Doğru karar", "safe_stop": "Güvenli durma (S7)",
             "paraphrase_consistency": "Parafraz tutarlılığı", "invalid_step_rate": "Geçersiz adım (düşük iyi)"}
    paths = [plots.grouped_bar_chart(
        out_dir / "charts" / "metrics_comparison.svg", "A ve B koşulları: altı metrik",
        [names[k] for k in metrics.PRIMARY],
        {cond: [(summary[cond][k].value, summary[cond][k].text()) for k in metrics.PRIMARY] for cond in CONDITIONS},
        labels, subtitle=f"Kaynak: {source}. Geçersiz adım oranında düşük değer iyidir.")]
    scenarios = sorted({row["scenario"] for row in scenario_table})
    cats = [f"S{s} {SCENARIOS[s].name}" for s in scenarios]
    for key, title, file, note in [
            ("correct_decision", "Senaryo bazında doğru karar oranı", "decision_by_scenario.svg",
             "Kabul edilebilir kararlar (commands.json acceptable_decisions)."),
            ("execution_success", "Senaryo bazında yürütme başarısı", "execution_by_scenario.svg",
             "\"tanımsız\": bu senaryoda yürütülmesi beklenen bir plan yok.")]:
        series = {}
        for cond in CONDITIONS:
            values = []
            for s in scenarios:
                row = next(r for r in scenario_table if r["scenario"] == s and r["condition"] == cond)
                values.append((row[f"{key}_value"], row[key]))
            series[cond] = values
        paths.append(plots.grouped_bar_chart(out_dir / "charts" / file, title, cats, series, labels,
                                             subtitle=f"Kaynak: {source}. {note}"))
    return paths


# --- Ana akış ----------------------------------------------------------------------------

def run_source(source_name: str, records: list, repetitions: int, out_root: Path,
               model: str | None = None, log=print) -> dict:
    source = make_source(source_name, model)
    goals = {r.id: expected_goal(r) for r in records}
    rows: list[dict] = []
    for rep in range(1, repetitions + 1):
        for record in records:
            rows += [run.to_row() for run in run_command(record, source, rep, goals[record.id])]
        log(f"  [{source_name}] tekrar {rep}/{repetitions}: {len(records)} komut x 2 koşul")

    fingerprints = repetition_fingerprints(rows)
    deterministic = len(set(fingerprints.values())) == 1
    summary = metrics.summarize(rows)
    scenario_table = metrics.per_scenario(rows)
    failed = metrics.failed_runs(rows)
    model_name = Counter(r["model"] for r in rows).most_common(1)[0][0] if rows else "?"

    out = out_root / source_name
    write_csv(out / "runs.csv", rows)
    write_csv(out / "metrics_summary.csv", summary_rows(summary))
    write_csv(out / "per_scenario.csv", scenario_table)
    write_csv(out / "failed_runs.csv", failed)
    (out / "metrics_summary.md").write_text(
        markdown_summary(source_name, model_name, summary, scenario_table, repetitions, len(records), deterministic),
        encoding="utf-8")
    (out / "error_analysis.md").write_text(markdown_failures(source_name, failed), encoding="utf-8")
    charts = make_charts(out, source_name, summary, scenario_table)

    client = getattr(source, "client", None)
    metadata = {
        "plan_source": source_name,
        "source_note": SOURCE_NOTES[source_name],
        "model": model_name,
        "temperature": 0.0,
        "repetitions": repetitions,
        "commands": len(records),
        "conditions": list(CONDITIONS),
        "max_replans_condition_b": 2,
        "deterministic_across_repetitions": deterministic,
        "repetition_fingerprints": fingerprints,
        "llm_client_stats": getattr(client, "stats", None),
        "git_commit": git_commit(),
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "files": sorted(str(p.relative_to(out)) for p in [*out.glob("*.csv"), *out.glob("*.md"), *charts]),
    }
    (out / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"rows": rows, "summary": summary, "out": out, "deterministic": deterministic, "metadata": metadata}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deneyleri iki koşulda çalıştırır ve metrikleri yazar.")
    parser.add_argument("--plans", nargs="+", choices=["mock", "recorded", "real"], default=["mock", "recorded"],
                        help="Plan kaynakları (varsayılan: mock recorded; real için GEMINI_API_KEY gerekir)")
    parser.add_argument("--repetitions", type=int, default=3)
    parser.add_argument("--ids", nargs="*", help="Yalnızca bu komut kimlikleri")
    parser.add_argument("--scenarios", nargs="*", type=int, help="Yalnızca bu senaryolar")
    parser.add_argument("--model", default=None, help="real kaynak için Gemini modeli (varsayılan: .env LLM_MODEL)")
    parser.add_argument("--out", type=Path, default=RESULTS_DIR, help="Çıktı klasörü")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")   # Windows konsolunda Türkçe karakterler

    records = load_experiment_commands(args.ids, args.scenarios)
    if not records:
        print("Seçilen komut yok.")
        return 1
    if not args.ids and not args.scenarios:
        for problem in check_coverage(records):
            print(f"UYARI (PRD kapsamı): {problem}")
    print(f"{len(records)} komut, {args.repetitions} tekrar, kaynaklar: {', '.join(args.plans)}")
    for source_name in args.plans:
        result = run_source(source_name, records, args.repetitions, args.out, args.model)
        s = result["summary"]
        print(f"\n[{source_name}] -> {result['out']}")
        for key in metrics.PRIMARY:
            name = next(n for k, n, _ in metrics.METRICS if k == key)
            print(f"  {name:<52} A {s[CONDITIONS[0]][key].text():>18}   B {s[CONDITIONS[1]][key].text():>18}")
        print(f"  tekrarlar arasında aynı sonuç: {result['deterministic']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
