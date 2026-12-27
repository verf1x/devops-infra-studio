"""Provision only the isolated guest. Keep the grader on the host."""
import base64
import io
from pathlib import Path
import socket
import tarfile

import guest
from hosts import LabError, run

API = Path("../nginx-502/scripts")
FILES = {
    "compose.yaml": Path("infra/compose.yaml"),
    "orders.conf": Path("infra/orders.conf"),
    "prometheus.yml": Path("infra/prometheus.yml"),
    "datasource.yml": Path("../nginx-502/infra/compose/datasource.yml"),
    **{f"api/{name}": API / name for name in ("api.py", "Dockerfile", "requirements.txt")},
}


STEPS = {"install.sh": 1200, "db.sh": 120, "start.sh": 300, "incident.sh": 90, "cleanup.sh": 90}


def preflight():
    for service in ("VMnetDHCP", "VMware NAT Service"):
        state = run("powershell", "-NoProfile", "-NonInteractive", "-Command",
                    f"(Get-Service -Name '{service}' -ErrorAction SilentlyContinue).Status")
        if state.strip() != "Running":
            raise LabError(f"Нужна запущенная служба {service}.")
    for path in [*FILES.values(), *(Path("scripts") / name for name in (*STEPS, "check.py"))]:
        if not path.is_file():
            raise LabError("Неполная копия лаборатории. Проверьте файлы проекта.")
    for host in ("archive.ubuntu.com", "security.ubuntu.com", "registry-1.docker.io",
                 "auth.docker.io", "pypi.org", "files.pythonhosted.org"):
        try:
            with socket.create_connection((host, 443), timeout=5):
                pass
        except OSError as exc:
            raise LabError(f"Недоступен источник пакетов {host}:443.") from exc


def upload(vm):
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as bundle:
        for name, path in FILES.items():
            content = path.read_text(encoding="utf-8").encode()
            info = tarfile.TarInfo(name)
            info.size = len(content)
            bundle.addfile(info, io.BytesIO(content))
    result = guest.ssh(vm.work, "sudo -n mkdir -p /opt/orders && base64 -d | sudo -n tar xz -C /opt/orders",
                       base64.b64encode(archive.getvalue()).decode())
    if result.returncode:
        raise LabError("Не удалось передать файлы по SSH.")


def step(vm, script):
    content = Path("scripts", script).read_text(encoding="utf-8")
    return guest.ssh(vm.work, "cd /opt/orders && sudo -n bash -s >>/tmp/gateway-setup.log 2>&1",
                     content, timeout=STEPS[script]).returncode


def check(vm, *, silent=False):
    result = guest.ssh(vm.work, "cd /opt/orders && sudo -n python3 -",
                       Path("scripts/check.py").read_text(encoding="utf-8"), timeout=85)
    if result.returncode not in (0, 1, 2) or not result.stdout:
        raise LabError("Не удалось выполнить проверку в гостевой ОС.")
    if not silent:
        print(result.stdout.decode().strip())
    return result.returncode


def prepare(vm):
    guest.wait_boot(vm)
    upload(vm)
    print("Подготовка пакетов и образов внутри ВМ…", flush=True)
    if step(vm, "install.sh"):
        raise LabError("Не удалось установить зависимости в ВМ. Проверьте NAT и доступ к репозиториям.")
    if step(vm, "db.sh"):
        raise LabError("База данных не готова.")
    print("База данных готова.", flush=True)
    if step(vm, "start.sh") or check(vm, silent=True):
        raise LabError("Не подтверждена штатная работа стенда.")
    print("Штатная работа подтверждена.", flush=True)
    if step(vm, "incident.sh"):
        raise LabError("Не удалось подтвердить исходный сбой.")
    print("Симптом воспроизведён. HTTP 502.")


def teardown(vm):
    if (vm.work / "ssh.config").exists() and vm.running():
        try:
            if not step(vm, "cleanup.sh"):
                return
        except LabError:
            pass
        print("Очистка внутри ВМ недоступна. Вложенные ресурсы будут удалены с диском попытки.")
