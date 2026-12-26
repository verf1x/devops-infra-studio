import argparse
import json
from pathlib import Path
import subprocess
import sys

LABS = Path(__file__).resolve().parent / "labs"


def approved_version(path, lab):
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeError):
        return False
    if "spec_version" not in lab:
        return (path.parent.name == lab.get("id") == "saint-john"
                and bool(lines) and lines[0].startswith("# "))
    version = lab["spec_version"]
    return (type(version) is int and version > 0
            and len(lines) >= 4 and lines[0] == lines[3] == "---"
            and set(lines[1:3]) == {f"version: {version}", "status: approved"})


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
    if args.action in ("start", "reset"):
        if not approved_version(manifest.parent / "spec.md", lab):
            parser.error("Проверьте версию и статус в spec.md. Нужен пакет для согласованной версии.")
    providers = lab["providers"]
    # A package can select a compatible provider using its own host checks.
    runner = manifest.parent / "infra" / "run.py"
    provider = args.provider
    if not runner.is_file() and not provider:
        if len(providers) == 1:
            provider = next(iter(providers))
        elif sys.stdin.isatty():
            provider = input("Выберите вариант запуска (" + ", ".join(providers) + "): ")
    if provider not in providers and not (provider is None and runner.is_file()):
        parser.error("Доступные варианты --provider — " + ", ".join(providers))
    if runner.is_file():
        options = [provider or ""]
    else:
        runner = runner.parent / provider / "run.py"
        options = []
    return subprocess.call([sys.executable, "-X", "utf8", runner, args.action, *options], cwd=manifest.parent)


if __name__ == "__main__":
    sys.exit(main())
