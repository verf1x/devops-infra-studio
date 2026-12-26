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


def preflight(provider):
    spec = PROVIDERS[provider]
    if platform.system() not in spec["hosts"]:
        raise LabError("нужна ОС " + " / ".join(spec["hosts"]).replace("Darwin", "macOS"))
    if platform.machine().lower() not in ("amd64", "x86_64") or (
        sys.platform == "darwin" and run("sysctl", "-in", "hw.optional.arm64") == "1"
    ):
        raise LabError("нужны хост и образ x86-64")
    if provider in ("vmware", "fusion"):
        run("vmrun", "-T", "ws" if provider == "vmware" else "fusion", "list")
        tool("vmware-vdiskmanager")
    elif provider == "virtualbox":
        info = run("VBoxManage", "list", "hostinfo")
        if "supports HW virtualization: no" in info:
            raise LabError("нет аппаратной виртуализации")
    elif provider == "hyperv":
        hyperv("probe")
        tool("qemu-img")
    elif provider == "kvm":
        tool("qemu-img")
        tool("virt-install")
        if not os.access("/dev/kvm", os.R_OK | os.W_OK):
            raise LabError("нет доступа к /dev/kvm")
        if "default" not in run("virsh", "-c", "qemu:///system", "net-list", "--name").splitlines():
            raise LabError("нужна активная сеть default с NAT и DHCP")
    elif provider == "parallels":
        run("prlctl", "list", "-a")
        tool("prl_convert")
        tool("qemu-img")
    for command in ("ssh", "ssh-keygen"):
        tool(command)
    for module in ("psutil", "pycdlib"):
        if importlib.util.find_spec(module) is None:
            raise LabError(f"нет {module}, см. requirements.txt")
    import psutil
    if (os.cpu_count() or 0) < 2 or psutil.virtual_memory().available < spec["memory_mib"] * 2**20:
        raise LabError("нужны 2 vCPU и 2048 МиБ свободной памяти")
    if shutil.disk_usage(".").free < spec["disk_mib"] * 2**20:
        raise LabError("нужно 10 ГиБ свободного места на диске")
    image = image_path(provider)
    if not image.is_file():
        raise LabError(f"нет образа {image.name}, см. STUDIO_IMAGE_DIR")
    if image.is_relative_to(STATE) or digest(image) != LAB["images"][spec["image"]]:
        raise LabError("образ несовместим или не совпадает SHA-256")
