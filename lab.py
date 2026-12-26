import argparse
import json
from pathlib import Path
import subprocess
import sys

LABS = Path(__file__).resolve().parent / "labs"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["check", "list", "hint", "start", "destroy", "status", "reset"])
    parser.add_argument("id", nargs="?")
    parser.add_argument("--provider")
    args = parser.parse_args()
    packages = {path.parent.name: path for path in LABS.glob("*/lab.yaml")}
    if args.action == "list":
        for key in sorted(packages):
            lab = json.loads(packages[key].read_text(encoding="utf-8"))
            print(f"{key} — {lab['title']}. {lab['goal']}")
            for name, spec in lab["providers"].items():
                hosts = ", ".join(spec["hosts"]).replace("Darwin", "macOS")
                tested = ", ".join(spec["verified"]) or "пока нет"
                print(f"  {name} — Python 3.10+, {spec['tools']}, {hosts}, "
                      f"{'/'.join(spec['architectures'])}, память {spec['memory_mib']} МиБ, "
                      f"диск {spec['disk_mib']} МиБ. Проверено — {tested}.")
        return 0
    if args.id not in packages:
        parser.error("Лаборатория не найдена")
    manifest = packages[args.id]
    lab = json.loads(manifest.read_text(encoding="utf-8"))
    if args.action == "hint":
        print(lab.get("hint") or "Подсказки нет.")
        return 0
    providers = lab["providers"]
    # A package can select a compatible provider using its own host checks.
    shared = manifest.parent / "infra" / "run.py"
    if shared.is_file():
        if args.provider is not None and args.provider not in providers:
            parser.error("Доступные варианты --provider — " + ", ".join(providers))
        return subprocess.call([sys.executable, "-X", "utf8", shared, args.action, args.provider or ""],
                               cwd=manifest.parent)
    provider = args.provider
    if not provider and len(providers) == 1:
        provider = next(iter(providers))
    if not provider and sys.stdin.isatty():
        provider = input("Выберите вариант запуска (" + ", ".join(providers) + "): ")
    if provider not in providers:
        parser.error("Доступные варианты --provider — " + ", ".join(providers))
    runner = manifest.parent / "infra" / provider / "run.py"
    return subprocess.call([sys.executable, "-X", "utf8", runner, args.action], cwd=manifest.parent)


if __name__ == "__main__":
    sys.exit(main())
