import json
from pathlib import Path
import shutil
import socket
import sys
import uuid

import guest
from drivers import DRIVERS
from hosts import LAB, PROVIDERS, STATE, LabError, image_path, preflight

RECORD = STATE / "attempt.json"


def choose(requested):
    ready, errors = [], []
    for provider in [requested] if requested else PROVIDERS:
        try:
            preflight(provider)
        except (LabError, OSError) as exc:
            errors.append(f"{provider} — {exc}")
        else:
            ready.append(provider)
    if not ready:
        raise LabError("Нет подходящей среды. " + " | ".join(errors))
    if len(ready) == 1:
        return ready[0]
    options = ", ".join(ready)
    if sys.stdin.isatty() and sys.stdout.isatty():
        try:
            selected = input(f"Выберите гипервизор ({options}): ").strip()
        except EOFError:
            selected = ""
        if selected in ready:
            return selected
    raise LabError(f"Укажите --provider. Подходят {options}.")


def save(state):
    tmp = RECORD.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(RECORD)


def machine(state):
    uid = state["id"]
    if not isinstance(uid, str) or str(uuid.UUID(uid, version=4)) != uid or state["provider"] not in DRIVERS:
        raise LabError("Повреждена запись попытки.")
    work = STATE / uid
    if work.resolve() != work or (work / "owner").read_text() != state["provider"] + ":" + uid:
        raise LabError("Не удалось подтвердить принадлежность файлов.")
    return DRIVERS[state["provider"]](work, state)


def create(provider):
    state = {"provider": provider, "id": str(uuid.uuid4()), "ready": False}
    if provider == "virtualbox":
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            state["port"] = sock.getsockname()[1]
    work = STATE / state["id"]
    work.mkdir(mode=0o700)
    (work / "owner").write_text(provider + ":" + state["id"])
    save(state)
    vm = machine(state)
    try:
        guest.seed(work)
        vm.create(image_path(provider))
        guest.prepare(vm)
    except (Exception, KeyboardInterrupt):
        print("Запуск прерван. Для очистки выполните destroy linux-service.", file=sys.stderr)
        raise
    state["ready"] = True
    save(state)
    return vm


def destroy(vm):
    vm.destroy()
    shutil.rmtree(vm.work)
    RECORD.unlink()
    print("Стенд удалён.")


def main(action, requested):
    vm = None
    if RECORD.exists():
        state = json.loads(RECORD.read_text())
        vm = machine(state)
        if requested and requested != vm.provider:
            raise LabError(f"Текущая попытка использует {vm.provider}. Сначала выполните destroy linux-service.")
        if action == "destroy":
            destroy(vm)
            return 0
        if action == "reset":
            provider = choose(vm.provider)
            print("Изменения ВМ будут потеряны. Сеансы SSH закроются.", flush=True)
            destroy(vm)
            vm = create(provider)
        elif not state["ready"] or not vm.running():
            raise LabError("Стенд не готов. Выполните reset или destroy linux-service.")
        elif action == "check":
            return guest.check(vm)
        elif action in ("status", "start"):
            address = vm.address()
            if not address:
                raise LabError("Не получен адрес ВМ. Проверьте сеть гипервизора.")
            guest.configure(vm.work, address, vm.port)
    elif action in ("start", "reset"):
        vm = create(choose(requested))
    elif action == "check":
        raise LabError("Проверка недоступна. Сначала выполните start linux-service.")
    else:
        print("Стенд отсутствует.")
        return 0
    print(f"Стенд запущен ({vm.provider}).", LAB["goal"])
    print("Вход из корня проекта:")
    print(f"ssh -F labs/linux-service/.state/{vm.uid}/ssh.config studio")
    return 0


if __name__ == "__main__":
    try:
        if STATE != Path.cwd() / ".state":
            raise LabError("Нельзя использовать ссылку вместо каталога состояния.")
        STATE.mkdir(mode=0o700, exist_ok=True)
        with (STATE / "lock").open("a+b") as lock:
            if sys.platform == "win32":
                import msvcrt
                msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            sys.exit(main(*sys.argv[1:]))
    except (LabError, OSError, ValueError, KeyError, TypeError) as error:
        print(f"linux-service — {error}", file=sys.stderr)
        sys.exit(2)
