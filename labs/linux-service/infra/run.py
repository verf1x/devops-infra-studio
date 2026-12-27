import json
from pathlib import Path
import shutil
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
            preflight(provider, DRIVERS[provider])
        except (LabError, OSError) as exc:
            errors.append(f"{provider} — {exc}")
        else:
            ready.append(provider)
    if not ready:
        if requested:
            raise LabError(errors[0])
        raise LabError("Нет подходящей среды. Достаточно одного из перечисленных гипервизоров.\n  "
                       + "\n  ".join(errors))
    if len(ready) == 1:
        return ready[0]
    options = "\n".join(f"  {number}. --provider {name}" for number, name in enumerate(ready, 1))
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise LabError(f"Повторите команду с одним из вариантов:\n{options}")
    print(f"Доступные гипервизоры:\n{options}")
    try:
        selected = input("Введите номер или название гипервизора: ").strip()
    except EOFError:
        selected = ""
    for number, name in enumerate(ready, 1):
        if selected in (str(number), name):
            return name
    raise LabError("Гипервизор не выбран. Стенд не создан.")


def save(state):
    tmp = RECORD.with_suffix(".tmp")
    tmp.write_text(json.dumps(state))
    tmp.replace(RECORD)


def attempt_path(state):
    uid = state["id"]
    if not isinstance(uid, str) or str(uuid.UUID(uid, version=4)) != uid or state["provider"] not in DRIVERS:
        raise LabError("Повреждена запись попытки.")
    work = STATE / uid
    if work.resolve() != work:
        raise LabError("Недопустимый путь попытки.")
    return work


def machine(state):
    work = attempt_path(state)
    if (work / "owner").read_text() != state["provider"] + ":" + state["id"]:
        raise LabError("Не удалось подтвердить принадлежность файлов.")
    return DRIVERS[state["provider"]](work, state)


def create(provider):
    state = {"provider": provider, "id": str(uuid.uuid4()), "ready": False}
    state.update(DRIVERS[provider].parameters())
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


def finish_cleanup(state):
    work = attempt_path(state)
    retiring = work.with_suffix(".removing")
    if work.exists():
        machine(state)  # Confirm the marker before the atomic rename.
        if retiring.exists():
            raise LabError("Путь очистки занят.")
        work.rename(retiring)
    if retiring.exists():
        if retiring.resolve() != retiring:
            raise LabError("Недопустимый путь очистки.")
        shutil.rmtree(retiring)
    RECORD.unlink()


def destroy(vm, state):
    vm.destroy()
    state["detached"] = True
    save(state)
    finish_cleanup(state)
    print("Стенд удалён.")


def main(action, requested):
    vm = None
    state = json.loads(RECORD.read_text()) if RECORD.exists() else None
    if state is not None and state.get("detached") is True:
        if action not in ("destroy", "reset", "start"):
            raise LabError("Удаление прервано. Завершите destroy linux-service.")
        finish_cleanup(state)
        state = None
    if state is not None:
        vm = machine(state)
        if requested and requested != vm.provider:
            raise LabError(f"Текущая попытка использует {vm.provider}. Сначала выполните destroy linux-service.")
        if action == "destroy":
            destroy(vm, state)
            return 0
        if action == "reset":
            provider = choose(vm.provider)
            print("Изменения ВМ будут потеряны. Сеансы SSH закроются.", flush=True)
            destroy(vm, state)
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
