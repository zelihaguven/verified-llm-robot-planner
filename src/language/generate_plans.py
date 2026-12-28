"""Komut setindeki komutları plana çevirip data/llm_plans/ altına kaydeder.

Örnekler:
    # İlk 10 gerçek LLM planı (2. hafta teslimi, Kişi 4'e):
    python -m src.language.generate_plans --llm-mode real --limit 10

    # Belirli senaryolar, iki mod birden:
    python -m src.language.generate_plans --llm-mode real --scenarios 1 2 3 --modes verified llm_only

    # İnternetsiz deneme (mock):
    python -m src.language.generate_plans --llm-mode mock

``--out`` verilmezse yalnızca real mod ``data/llm_plans/`` altına yazar; mock ve ollama çıktısı
``data/llm_plans/<llm modu>/`` altına gider, böylece kayıtlı gerçek planların üzerine yazılmaz.

Çıktı: her komut ve mod için ``<out>/<mod>/<komut_id>.json`` dosyası
(plan + ham yanıtlar + kaç düzeltme gerektiği) ve ``<out>/summary.json``.
Önbellek sayesinde aynı komut ikinci kez API'ye gönderilmez.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from src.common.llm_client import LLMClient, LLMError
from src.language.commands import REPO_ROOT, load_commands
from src.language.interpreter import MODES, CommandInterpreter
from src.language.scenes import load_scene


def default_out_dir(llm_mode: str) -> Path:
    """Kayıtlı gerçek planlar korunsun diye real dışındaki modlara ayrı klasör verir."""
    base = REPO_ROOT / "data" / "llm_plans"
    return base if llm_mode == "real" else base / llm_mode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.language.generate_plans")
    parser.add_argument("--llm-mode", choices=["mock", "real", "ollama"], default=None)
    parser.add_argument("--modes", nargs="+", choices=MODES, default=["verified"])
    parser.add_argument("--scenarios", nargs="+", type=int, default=None)
    parser.add_argument("--ids", nargs="+", default=None, help="Sadece bu komut kimlikleri (ör. s1_01 s2_03)")
    parser.add_argument("--limit", type=int, default=None, help="En fazla bu kadar komut")
    parser.add_argument("--model", default=None, help="Model adını geçersiz kıl (ör. deneyler için Flash)")
    parser.add_argument("--out", default=None,
                        help="Varsayılan: data/llm_plans (real), data/llm_plans/<llm modu> (mock, ollama)")
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    records = load_commands()
    if args.scenarios:
        records = [r for r in records if r.scenario in args.scenarios]
    if args.ids:
        records = [r for r in records if r.id in args.ids]
    if args.limit:
        records = records[: args.limit]

    client = LLMClient(mode=args.llm_mode)
    out_dir = Path(args.out) if args.out else default_out_dir(client.mode)
    summary = []
    for mode in args.modes:
        interp = CommandInterpreter(client=client, mode=mode, model=args.model)
        (out_dir / mode).mkdir(parents=True, exist_ok=True)
        for rec in records:
            scene = load_scene(rec.scene_id)
            try:
                trace = interp.interpret_with_trace(rec.command, scene, scene_id=rec.scene_id)
            except LLMError as exc:
                print(f"[{mode}] {rec.id}: LLM hatası: {exc}", file=sys.stderr)
                summary.append({"id": rec.id, "mode": mode, "error": str(exc)})
                continue
            record = {"id": rec.id, "scenario": rec.scenario, "scene_id": rec.scene_id,
                      "expected_decision": rec.expected_decision,
                      "llm_mode": client.mode, "model": args.model or client.model, **trace.to_dict()}
            path = out_dir / mode / f"{rec.id}.json"
            path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            status = trace.plan.status if trace.plan else "SCHEMA_FAIL"
            print(f"[{mode}] {rec.id}: {status} (deneme: {trace.attempts})")
            summary.append({"id": rec.id, "mode": mode, "status": status,
                            "attempts": trace.attempts, "schema_valid": trace.schema_valid})

    (out_dir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                                          encoding="utf-8")
    valid = sum(1 for s in summary if s.get("schema_valid"))
    print(f"\nŞemaya uyan: {valid}/{len(summary)} | LLM istatistikleri: {client.stats}")
    return 0 if valid == len(summary) else 1


if __name__ == "__main__":
    raise SystemExit(main())
