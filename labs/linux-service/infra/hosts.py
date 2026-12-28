"""Read-only checks before creating any guest resources."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys

LAB = json.loads(Path("lab.yaml").read_text(encoding="utf-8"))
PROVIDERS = LAB["providers"]
STATE = Path(".state").resolve()


class LabError(Exception):
    pass


def tool(command):
    if path := shutil.which(command):
        return path
    for folder in (Path(os.getenv("ProgramFiles(x86)", ".")) / "VMware/VMware Workstation",
                   Path(os.getenv("ProgramFiles", ".")) / "VMware/VMware Workstation",
                   Path(os.getenv("ProgramFiles", ".")) / "Oracle/VirtualBox",
                   Path("/Applications/VMware Fusion.app/Contents/Library"),
                   Path("/Applications/Parallels Desktop.app/Contents/MacOS"),
                   Path("/Applications/VirtualBox.app/Contents/MacOS")):
        path = folder / (command + (".exe" if os.name == "nt" else ""))
        if path.is_file():
            return str(path)
    raise LabError(f"не найдена команда {command}")


def run(command, *args, timeout=30):
    try:
        proc = subprocess.run([tool(command), *map(str, args)], capture_output=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise LabError(f"{command} не отвечает") from exc
    if proc.returncode:
        detail = (proc.stderr or proc.stdout).strip().splitlines()
        reason = detail[-1][:200] if detail else f"код {proc.returncode}"
        raise LabError(f"{command} — {reason}")
    return proc.stdout.strip()


def hyperv(action, *args):
    return run("powershell", "-NoProfile", "-NonInteractive", "-File", "infra/hyperv.ps1",
               action, *args, timeout=90)


def image_path(provider):
    suffix = PROVIDERS[provider]["image"]
    directory = Path(os.environ.get("STUDIO_IMAGE_DIR", Path.home() / ".devops-infra-studio/images"))
    return directory.expanduser().resolve() / f"ubuntu-24.04-server-cloudimg-amd64.{suffix}"


def digest(path):
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def cpu_count(spec):
    return spec.get("cpus_by_host", {}).get(platform.system(), spec["cpus"])


def preflight(provider, driver, reclaim_mib=0):
    spec = PROVIDERS[provider]
    if platform.system() not in spec["hosts"]:
        raise LabError("нужна ОС " + " / ".join(spec["hosts"]).replace("Darwin", "macOS"))
    arch = platform.machine().lower()
    if arch == "amd64":
        arch = "x86_64"
    if sys.platform == "darwin" and run("sysctl", "-in", "hw.optional.arm64") == "1":
        arch = "arm64"  # Rosetta can report an Intel process on Apple Silicon.
    if arch not in spec["architectures"]:
        raise LabError(f"архитектура хоста {arch}, нужны {' / '.join(spec['architectures'])}")
    if arch != "x86_64":
        raise LabError("для образа Ubuntu amd64 нужен хост x86-64")
    driver.probe(provider)
    for command in ("ssh", "ssh-keygen"):
        tool(command)
    for module in ("psutil", "pycdlib"):
        if importlib.util.find_spec(module) is None:
            raise LabError(f"нет {module}, см. requirements.txt")
    check_capacity(spec, reclaim_mib)
    image = image_path(provider)
    if not image.is_file():
        raise LabError(f"нет образа {image.name}, см. STUDIO_IMAGE_DIR")
    if image.is_relative_to(STATE) or digest(image) != LAB["images"][spec["image"]]:
        raise LabError("образ несовместим или не совпадает SHA-256")


def check_capacity(spec, reclaim_mib=0):
    import psutil
    cpus = cpu_count(spec)
    if (os.cpu_count() or 0) < cpus or psutil.virtual_memory().available < (spec["memory_mib"] - reclaim_mib) * 2**20:
        raise LabError(f"нужны {cpus} vCPU и {spec['memory_mib']} МиБ свободной памяти")
    if shutil.disk_usage(".").free < spec["disk_mib"] * 2**20:
        raise LabError(f"нужно {spec['disk_mib']} МиБ свободного места на диске")
