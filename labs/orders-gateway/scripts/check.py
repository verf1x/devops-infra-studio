"""Run inside the guest, independently of the learner's working files."""
import json
import signal
import subprocess
import sys
import uuid
from http.client import HTTPConnection, HTTPException
from urllib.parse import urlencode


def request(port, path, item=None):
    connection = HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        data = json.dumps({"item": item}) if item else None
        connection.request("POST" if data else "GET", path, data, {"Content-Type": "application/json"})
        response = connection.getresponse()
        body = response.read(65536)
        if response.status not in (200, 201):
            return response.status, None
        return response.status, json.loads(body)
    finally:
        connection.close()


def compose(*args):
    return subprocess.check_output(["docker", "compose", *args], stderr=subprocess.STDOUT,
                                   timeout=5, text=True).strip()


def sql(statement):
    return compose("exec", "-T", "db", "psql", "-XAtq", "-v", "ON_ERROR_STOP=1",
                   "-U", "orders", "-c", statement)


def seed():
    return all(request(8080, "/orders/seed-1") == (200, {"id": "seed-1", "item": "tea"})
               for _ in range(3))


def roundtrip():
    item = uuid.uuid4().hex
    changed = uuid.uuid4().hex
    try:
        status, created = request(8080, "/orders", item)
        if status != 201 or not isinstance(created, dict):
            return False
        key = str(uuid.UUID(created["id"]))
        if created != {"id": key, "item": item}:
            return False
        if sql(f"UPDATE orders SET item='{changed}' WHERE id='{key}' AND item='{item}' RETURNING id") != key:
            return False
        path = "/orders/" + key
        if request(8080, path) != (200, {"id": key, "item": changed}):
            return False
        marker = f"GET {path} HTTP/"
        access = subprocess.check_output(["tail", "-n", "100", "/var/log/nginx/access.log"],
                                         timeout=2, text=True)
        return marker in access and marker in compose("logs", "--tail", "100", "api")
    finally:
        sql(f"DELETE FROM orders WHERE item IN ('{item}', '{changed}')")


def monitoring():
    target = '{job="orders",instance="api:8000"}'
    counter = 'orders_created_total{job="orders",instance="api:8000",replica="gateway"}'
    query = urlencode({"query": f"up{target} == 1 and on(job,instance) (time() - timestamp({counter}) < 15)"})
    for port, prefix in ((9090, ""), (3000, "/api/datasources/proxy/uid/prometheus")):
        status, result = request(port, prefix + "/api/v1/query?" + query)
        if status != 200 or not any(r["value"][1] == "1" for r in result["data"]["result"]):
            return False
    return True


def expired(*_):
    raise TimeoutError


def main():
    signal.signal(signal.SIGALRM, expired)
    result = 0
    for name, check, limit, count in [
        ("Исходный заказ", seed, 9, 1),
        ("Создание и чтение через весь маршрут", roundtrip, 15, 2),
        ("Метрики в Prometheus и Grafana", monitoring, 30, 1),
    ]:
        mark = "[+]"
        for _ in range(count):
            signal.alarm(limit)
            try:
                if not check():
                    mark = "[-]"
                    result = max(result, 1)
                    break
            except (ConnectionError, ValueError, KeyError, TypeError, AttributeError, HTTPException):
                result = max(result, 1)
                mark = "[-]"
                break
            except (OSError, subprocess.SubprocessError):
                mark = "[?]"
                result = 2
                break
            finally:
                signal.alarm(0)
        print(mark, name, flush=True)
    print(("Зачёт.", "Нет зачёта.", "Проверка не завершена.")[result])
    return result


if __name__ == "__main__":
    sys.exit(main())
