import json
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
from typing import NamedTuple
import uuid

LAB = json.loads(Path("lab.yaml").read_text(encoding="utf-8"))
STATE = Path(".state/attempt.json")


def docker_path() -> str:
    executable = shutil.which("docker")
    if not executable:
        raise RuntimeError("команда docker не найдена. Нужен Docker с Compose.")
    return executable


def docker(*args, timeout=15, **env):
    result = subprocess.run([docker_path(), *args], env={**os.environ, **env}, timeout=timeout,
                            capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Ошибка Docker")
    return result.stdout.strip()


def engine_info(starting):
    docker_path()
    if starting:
        try:
            version = docker("compose", "version", "--short")
        except RuntimeError as error:
            raise RuntimeError("Не найден Docker Compose.") from error
        parts = re.match(r"v?(\d+)\.(\d+)", version)
        if not parts or tuple(map(int, parts.groups())) < (2, 17):
            raise RuntimeError("Нужен Docker Compose 2.17 или новее.")
    try:
        info = json.loads(docker("info", "--format", "{{json .}}"))
        if not info.get("ID"):
            raise ValueError()
    except (RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        if "denied" in str(error).lower() or "отказано" in str(error).lower():
            raise RuntimeError("Недостаточно прав для доступа к Docker Engine.") from error
        raise RuntimeError("Нет связи с Docker Engine.") from error
    return info


def free_space(info):
    yield shutil.disk_usage(".").free
    if sys.platform == "linux" and info.get("DockerRootDir"):
        root = Path(info["DockerRootDir"])
        if root.exists():
            yield shutil.disk_usage(root).free
            return
    if sys.platform == "win32" and info.get("OperatingSystem") == "Docker Desktop" and shutil.which("wsl.exe"):
        result = subprocess.run(
            ["wsl.exe", "-d", "docker-desktop", "--", "df", "-Pk", "/mnt/docker-desktop-disk"],
            capture_output=True, timeout=10)
        if result.returncode == 0:
            columns = result.stdout.splitlines()[-1].split()
            if len(columns) >= 6 and columns[3].isdigit():
                yield int(columns[3]) * 1024
                return
    print("Свободное место в хранилище Docker проверить не удалось. Проверьте его отдельно.",
          file=sys.stderr)


def preflight(info):
    requirements = LAB["providers"]["compose"]
    aliases = {"amd64": "x86_64", "aarch64": "arm64"}
    for arch in [platform.machine().lower(), info["Architecture"].lower()]:
        if aliases.get(arch, arch) not in requirements["architectures"]:
            raise RuntimeError(f"Архитектура {arch} не поддерживается.")
    if platform.system() not in requirements["hosts"] or info["OSType"] != "linux":
        raise RuntimeError("Нужны Linux-контейнеры на Windows, Linux или macOS.")
    if info["MemTotal"] < requirements["memory_mib"] * 2**20:
        raise RuntimeError(f"Недостаточно памяти. Нужно {requirements['memory_mib']} МиБ.")
    if min(free_space(info)) < requirements["disk_mib"] * 2**20:
        raise RuntimeError(f"Недостаточно места на диске. Нужно {requirements['disk_mib']} МиБ.")
    for port in requirements["ports"]:
        with socket.socket() as sock:
            try:
                sock.bind(("127.0.0.1", port))
            except OSError as error:
                raise RuntimeError(f"Недоступен порт {port} на 127.0.0.1.") from error


class Resources(NamedTuple):
    container: str | None = None
    volume: str | None = None


def owned(attempt) -> Resources:
    """Check both resources before deleting either, even after a partial start."""
    name = attempt["name"]
    if not re.fullmatch("sj-[a-f0-9]{32}", name):
        raise RuntimeError("Повреждена запись попытки.")
    ids: list[str | None] = []
    for kind, resource in [("container", name), ("volume", name + "-journal")]:
        try:
            item = json.loads(docker(kind, "inspect", resource))[0]
        except RuntimeError as error:
            if "no such " + kind not in str(error).lower() and "no such object" not in str(error).lower():
                raise
            ids.append(None)
            continue
        labels = item.get("Config", item).get("Labels") or {}
        if labels.get("studio.attempt") != name or labels.get("com.docker.compose.project") != name:
            raise RuntimeError(f"Принадлежность {resource} не подтверждена. Операция отменена.")
        ids.append(item["Id"] if kind == "container" else item["Name"])
    return Resources(*ids)


def remove(resources: Resources):
    if resources.container:
        docker("rm", "-f", resources.container)
    if resources.volume:
        docker("volume", "rm", resources.volume)
    STATE.unlink()
    print("Стенд удалён.")


def create(engine):
    attempt = {"engine": engine, "name": "sj-" + uuid.uuid4().hex}
    name = attempt["name"]
    # Save the recovery key before Compose creates its first resource.
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(json.dumps(attempt))
    temporary.replace(STATE)
    try:
        docker("compose", "-p", name, "-f", "infra/compose/compose.yaml", "up",
               "--build", "--wait", "--wait-timeout", "30", timeout=150, ATTEMPT=name)
    except (RuntimeError, subprocess.TimeoutExpired):
        print("Запуск прерван. Для очистки выполните destroy saint-john.", file=sys.stderr)
        raise
    return name


def check(container):
    result = subprocess.run(
        [docker_path(), "exec", container, "/usr/local/bin/check.sh"],
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding="utf-8", timeout=15)
    print(result.stdout, end="")
    if result.returncode == 0:
        return 0
    if result.returncode == 1 and result.stdout.endswith("Нет зачёта.\n"):
        return 1
    raise RuntimeError("Самопроверка недоступна.")


def main(action):
    attempt = json.loads(STATE.read_text()) if STATE.exists() else None
    if not attempt and action == "check":
        raise RuntimeError("Самопроверка недоступна. Сначала запустите стенд.")
    if not attempt and action in ("destroy", "status"):
        print("Стенд отсутствует.")
        return 0
    info = engine_info(action in ("start", "reset"))
    if attempt and attempt["engine"] != info["ID"]:
        raise RuntimeError("Вернитесь к Docker Engine, где создана попытка.")
    resources = owned(attempt) if attempt else Resources()
    if action == "destroy":
        remove(resources)
        return 0
    if action in ("reset", "start"):
        preflight(info)
    if action == "reset" or not attempt:
        if attempt:
            print("Изменения текущей попытки будут потеряны.", flush=True)
            remove(resources)
        name = create(info["ID"])
    else:
        container = resources.container
        if not (container and resources.volume):
            raise RuntimeError("Запуск прерван. Выполните destroy saint-john и повторите start.")
        name = attempt["name"]
        state = docker("inspect", "-f", "{{.State.Status}}", container)
        if action == "check":
            return check(container)
        if state != "running":
            if action == "status":
                print(f"Стенд {name} остановлен. Выполните start saint-john.")
                return 0
            docker("start", container)
        for _ in range(30):
            health = docker("inspect", "-f", "{{.State.Health.Status}}", container)
            if health == "healthy":
                break
            if action == "status" or health != "starting":
                raise RuntimeError(f"Стенд не готов ({health}). Проверьте запуск или выполните reset saint-john.")
            time.sleep(1)
        else:
            raise RuntimeError("Стенд не готов. Проверьте status saint-john.")
    print("Стенд запущен.")
    print(LAB["title"], LAB["goal"])
    print("Вход в стенд:")
    print(f"docker exec -it --user learner {name} sh")
    return 0


def lock_attempt(file):
    # The OS releases this lock even when the process is interrupted.
    try:
        if sys.platform == "win32":
            import msvcrt
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(file, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        raise RuntimeError("Уже выполняется другая команда для этой попытки.") from error


if __name__ == "__main__":
    try:
        STATE.parent.mkdir(exist_ok=True)
        with (STATE.parent / "lock").open("a+b") as lock:
            lock_attempt(lock)
            sys.exit(main(sys.argv[1]))
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        print(f"saint-john: {error}", file=sys.stderr)
        sys.exit(2)
