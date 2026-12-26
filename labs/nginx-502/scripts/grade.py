import json
import signal
import sys
from http.client import HTTPConnection, HTTPException
from uuid import UUID

SEEDS = {"seed-1": "tea", "seed-2": "coffee"}


def deadline_expired(signum, frame):
    raise TimeoutError


def request(port, method, path, item=None):
    connection = HTTPConnection("127.0.0.1", port, timeout=2)
    # Socket timeouts alone reset after every chunk.
    if sys.platform == "linux":
        previous = signal.signal(signal.SIGALRM, deadline_expired)
        signal.alarm(2)
    try:
        body = json.dumps({"item": item}) if item else None
        connection.request(method, path, body, {"Content-Type": "application/json"})
        response = connection.getresponse()
        data = response.read(65536)
        try:
            order = json.loads(data)
        except (ValueError, RecursionError):
            order = None
        return response.status, response.getheader("X-Replica"), order
    finally:
        if sys.platform == "linux":
            signal.alarm(0)
            signal.signal(signal.SIGALRM, previous)
        connection.close()


def check_seeds(port):
    intact = balanced = True
    for key, item in SEEDS.items():
        replicas = set()
        for _ in range(8):
            status, replica, order = request(port, "GET", f"/orders/{key}")
            if status == 200:
                replicas.add(replica)
            if status != 200 or order != {"id": key, "item": item}:
                intact = False
        balanced &= replicas == {"api-a", "api-b"}
    return intact, balanced


def cleanup(port, created):
    failed = False
    for key in created:
        try:
            for _ in range(3):
                status, _, _ = request(port, "DELETE", f"/orders/{key}")
                if status != 502:
                    break
            failed |= status != 204
        except (HTTPException, OSError):
            failed = True
    if failed:
        raise OSError


def check_orders(port, incident=False):
    statuses = set()
    created = set()
    passed = True
    try:
        for _ in range(4):
            status, _, order = request(port, "POST", "/orders", "tea")
            statuses.add(status)
            if incident and status == 502:
                continue
            key = order.get("id") if isinstance(order, dict) else None
            try:
                valid = isinstance(key, str) and str(UUID(key)) == key
            except ValueError:
                valid = False
            if status != 201 or not valid or key in created:
                passed = False
                continue
            created.add(key)
            if incident:
                continue
            status, _, saved = request(port, "GET", f"/orders/{key}")
            if status != 200 or saved != order or saved != {"id": key, "item": "tea"}:
                passed = False
    finally:
        cleanup(port, created)
    return passed and (not incident or statuses == {201, 502})


def report(passed, criterion):
    print("[+]" if passed else "[-]", criterion)


def main(incident=False, port=18080):
    try:
        if incident:
            return 0 if check_orders(port, True) else 1
        intact, balanced = check_seeds(port)
        report(intact, "Исходные заказы доступны без ошибок.")
        report(balanced, "Обе реплики обслуживают клиентов.")
        writable = check_orders(port)
        report(writable, "Заказы создаются и читаются без ошибок.")
    except (HTTPException, OSError):
        if not incident:
            print("Проверка не завершена.")
        return 2
    if intact and balanced and writable:
        print("Зачёт.")
        return 0
    print("Нет зачёта.")
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:] == ["incident"]))
