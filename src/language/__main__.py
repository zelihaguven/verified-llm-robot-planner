"""Komut satırından tek bir komutu plana çevirir.

Örnekler:
    python -m src.language "Mutfaktaki kırmızı kupayı ofisteki masaya götür" --scene home_office
    python -m src.language "Kupayı getir" --scene home_office --mode llm_only --show-scene
    python -m src.language "Kupayı getir" --scene home_office --llm-mode real
"""

from __future__ import annotations

import argparse
import json
import sys

from src.common.llm_client import LLMClient
from src.language.interpreter import MODES, CommandInterpreter
from src.language.scene_summary import summarize_scene
from src.language.scenes import available_scenes, load_scene


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.language", description="Komut -> Plan JSON")
    parser.add_argument("command", help="Doğal dil komutu (tırnak içinde)")
    parser.add_argument("--scene", default="home_office", help=f"Sahne: {', '.join(available_scenes())}")
    parser.add_argument("--mode", choices=MODES, default="verified", help="verified (varsayılan) veya llm_only")
    parser.add_argument("--llm-mode", choices=["mock", "real", "ollama"], default=None,
                        help=".env içindeki LLM_MODE değerini bu çalıştırma için geçersiz kılar")
    parser.add_argument("--show-scene", action="store_true", help="LLM'e giden sahne özetini de yazdır")
    parser.add_argument("--trace", action="store_true", help="Ham yanıtları ve düzeltme denemelerini yazdır")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # Windows konsolunda Türkçe karakterler için

    scene = load_scene(args.scene)
    if args.show_scene:
        print(summarize_scene(scene, with_ids=(args.mode == "llm_only")))
        print("-" * 60)

    interp = CommandInterpreter(client=LLMClient(mode=args.llm_mode), mode=args.mode)
    trace = interp.interpret_with_trace(args.command, scene, scene_id=args.scene)
    if args.trace:
        print(json.dumps(trace.to_dict(), ensure_ascii=False, indent=2))
    elif trace.plan is not None:
        print(json.dumps(trace.plan.model_dump(), ensure_ascii=False, indent=2))
    else:
        print("Şemaya uyan plan üretilemedi. Hatalar:", trace.errors, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
