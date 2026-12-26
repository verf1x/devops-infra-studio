import json
from http.client import HTTPConnection, HTTPException
import os
from pathlib import Path
import platform
import re
import shutil
import socket
import subprocess
import sys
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
    host = os.environ.get("DOCKER_HOST")
    if (host and not host.startswith("unix:///")) or not docker(
        "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"
    ).startswith("unix:///"):
        raise RuntimeError("Нужен локальный Docker Engine с Unix-сокетом.")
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
    print("Свободное место в хранилище Docker проверить не удалось. Проверьте его отдельно.",
          file=sys.stderr)


def preflight(info, busy):
    requirements = LAB["providers"]["compose"]
    aliases = {"amd64": "x86_64", "aarch64": "arm64"}
    for arch in [platform.machine().lower(), info["Architecture"].lower()]:
        if aliases.get(arch, arch) not in requirements["architectures"]:
            raise RuntimeError(f"Архитектура {arch} не поддерживается.")
    if platform.system() not in requirements["hosts"] or info["OSType"] != "linux":
        raise RuntimeError("Нужны Linux-контейнеры и хост Linux.")
    if info["NCPU"] < 2:
        raise RuntimeError("Нужно минимум 2 CPU.")
    if info["MemTotal"] < requirements["memory_mib"] * 2**20:
        raise RuntimeError(f"Недостаточно памяти. Нужно {requirements['memory_mib']} МиБ.")
    if min(free_space(info)) < requirements["disk_mib"] * 2**20:
        raise RuntimeError(f"Недостаточно места на диске. Нужно {requirements['disk_mib']} МиБ.")
    for port in set(requirements["ports"]) - busy:
        with socket.socket() as sock:
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                sock.bind(("127.0.0.1", port))
                sock.listen()
            except OSError as error:
                raise RuntimeError(f"Недоступен порт {port} на 127.0.0.1.") from error


CONFIG = Path("infra/compose")
FILES = ("default.conf", "prometheus.yml", "datasource.yml")
SERVICES = {"api-a", "api-b", "nginx", "db", "prometheus", "grafana"}


def inventory(name):
    if not re.fullmatch("orders-[a-f0-9]{32}", name):
        raise RuntimeError("Повреждена запись попытки.")
    resources = {}
    for kind in ("container", "network", "volume"):
        flags = ["-a"] if kind == "container" else []
        ids = docker(kind, "ls", *flags, "-q", "--filter",
                     f"label=com.docker.compose.project={name}").split()
        items = json.loads(docker(kind, "inspect", *ids)) if ids else []
        for item in items:
            labels = item.get("Config", item).get("Labels") or {}
            if labels.get("studio.attempt") != name or labels.get("com.docker.compose.project") != name:
                raise RuntimeError("Не удалось подтвердить принадлежность ресурсов.")
        resources[kind] = items
    return resources


def remove(resources):
    for kind, items in resources.items():
        ids = [item["Name" if kind == "volume" else "Id"] for item in items]
        if ids:
            flags = ["-f"] if kind == "container" else []
            docker(kind, "rm", *flags, *ids, timeout=60)
    for file in FILES:
        (STATE.parent / file).unlink(missing_ok=True)
    STATE.unlink()
    print("Стенд удалён.")


def save(attempt):
    temporary = STATE.with_suffix(".tmp")
    temporary.write_text(json.dumps(attempt))
    temporary.replace(STATE)


def compose(name):
    return ["compose", "-p", name, "-f", str(CONFIG / "compose.yaml")]


def grade(*args, silent=False):
    return subprocess.run([sys.executable, "-X", "utf8", "scripts/grade.py", *args],
                          stdout=subprocess.DEVNULL if silent else None, timeout=100).returncode


def create(engine):
    name = "orders-" + uuid.uuid4().hex
    attempt = {"engine": engine, "name": name, "ready": False}
    save(attempt)
    for file in FILES:
        shutil.copyfile(CONFIG / file, STATE.parent / file)
    try:
        docker(*compose(name), "up", "--build", "--wait", "--wait-timeout", "90", timeout=300)
    except RuntimeError as error:
        raise RuntimeError("Не удалось собрать или запустить стенд. Проверьте доступ к Docker Hub "
                           "и PyPI, затем выполните destroy nginx-502.") from error
    if grade(silent=True):
        raise RuntimeError("Штатная работа не подтверждена. Выполните destroy nginx-502.")
    print("Штатная работа подтверждена.", flush=True)
    result = subprocess.run([docker_path(), *compose(name), "exec", "-T", "nginx", "sh", "-se"],
                            input=Path("scripts/incident.sh").read_bytes(),
                            capture_output=True, timeout=15)
    if result.returncode or grade("incident", silent=True):
        raise RuntimeError("Не удалось воспроизвести симптом. Выполните destroy nginx-502.")
    print("Симптом воспроизведён.")
    save({**attempt, "ready": True})
    return name


def monitoring_ready(running):
    ready = True
    for service, port, path in (("prometheus", 19090, "/-/ready"),
                                ("grafana", 13000, "/api/health")):
        ok = False
        if service in running:
            connection = HTTPConnection("127.0.0.1", port, timeout=2)
            try:
                connection.request("GET", path)
                with connection.getresponse() as response:
                    ok = response.status == 200
                    if ok and service == "grafana":
                        health = json.loads(response.read(65536))
                        ok = isinstance(health, dict) and health.get("database") == "ok"
            except (OSError, HTTPException, ValueError, RecursionError):
                ok = False
            finally:
                connection.close()
        print("[+]" if ok else "[-]", service, "доступен по HTTP.", flush=True)
        ready &= ok
    return ready


def main(action):
    attempt = json.loads(STATE.read_text()) if STATE.exists() else None
    if not attempt and action in ("destroy", "status", "check"):
        print("Стенд отсутствует.")
        return 2 if action == "check" else 0
    info = engine_info(action in ("start", "reset"))
    if attempt and attempt["engine"] != info["ID"]:
        raise RuntimeError("Вернитесь к Docker Engine, где создана попытка.")
    resources = inventory(attempt["name"]) if attempt else {}
    if action == "destroy":
        remove(resources)
        return 0
    containers = resources.get("container", [])
    running = {c["Config"]["Labels"]["com.docker.compose.service"] for c in containers
               if c["State"]["Status"] == "running"}
    if action in ("start", "reset"):
        busy = {int(p["HostPort"]) for c in containers
                for bindings in c["NetworkSettings"]["Ports"].values() for p in (bindings or [])}
        preflight(info, busy)
    if action == "reset" or not attempt:
        if attempt:
            print("Изменения текущей попытки будут потеряны.", flush=True)
            remove(resources)
        name = create(info["ID"])
    else:
        name = attempt["name"]
        if not attempt.get("ready"):
            raise RuntimeError("Запуск прерван. Выполните destroy nginx-502 и повторите start.")
        if action == "check":
            if "nginx" not in running:
                raise RuntimeError("Общий адрес недоступен. Проверьте status nginx-502.")
            if not monitoring_ready(running):
                print("Нет зачёта.")
                return 1
            return grade()
        if action == "start" and running != SERVICES:
            if len(containers) != len(SERVICES):
                raise RuntimeError("Состав стенда изменился. Проверьте status nginx-502.")
            docker(*compose(name), "start", timeout=90)
            containers = inventory(name)["container"]
        if any(c["State"].get("Health", {}).get("Status") != "healthy"
               or c["State"]["Status"] != "running" for c in containers) or len(containers) != len(SERVICES):
            raise RuntimeError("Не все сервисы готовы. Проверьте состояние контейнеров.")
    print("Стенд запущен.")
    print(LAB["title"], LAB["goal"])
    print("Заказы http://127.0.0.1:18080/orders · Prometheus http://127.0.0.1:19090 · Grafana http://127.0.0.1:13000")
    print(f"docker compose -p {name} -f labs/nginx-502/infra/compose/compose.yaml exec nginx sh")
    return 0


if __name__ == "__main__":
    try:
        if sys.platform != "linux":
            raise RuntimeError("Нужен хост Linux x86-64.")
        import fcntl
        STATE.parent.mkdir(exist_ok=True)
        with (STATE.parent / "lock").open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            sys.exit(main(sys.argv[1]))
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.TimeoutExpired) as error:
        print(f"nginx-502: {error}", file=sys.stderr)
        sys.exit(2)
