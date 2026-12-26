"""Exercise the learner CLI from an isolated Linux checkout with real Docker."""
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import tempfile
import time
import unittest
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[3]
LAB = "nginx-502"


class Orders(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for file in ROOT.glob("lab.*"):
            shutil.copy(file, self.root)
        self.package = self.root / "labs" / LAB
        shutil.copytree(ROOT / "labs" / LAB, self.package,
                        ignore=shutil.ignore_patterns(".state", "__pycache__"))

    def command(self, *args, code=0):
        result = subprocess.run(args, cwd=self.root, capture_output=True,
                                text=True, timeout=360)
        self.assertEqual(result.returncode, code, result.stdout + result.stderr)
        return result.stdout + result.stderr

    def cli(self, action, code=0):
        return self.command("bash", "lab.sh", action, LAB, code=code)

    def test_catalog(self):
        hint = self.cli("hint").strip()
        self.assertTrue(hint)
        listing = self.command("bash", "lab.sh", "list")
        self.assertIn(LAB, listing)
        self.assertNotIn(hint, listing)
        self.assertEqual(self.cli("hint").strip(), hint)
        self.cli("check", code=2)

    def request(self, path, data=None, port=18080):
        req = Request(f"http://127.0.0.1:{port}{path}", data=data,
                      headers={"Content-Type": "application/json"})
        try:
            with urlopen(req, timeout=2) as response:
                return response.status, response.headers.get("X-Replica"), json.load(response)
        except HTTPError as error:
            error.close()
            return error.code, None, None

    def incident(self):
        replies = [self.request("/orders", b'{"item":"tea"}') for _ in range(4)]
        self.assertEqual({code for code, _, _ in replies}, {201, 502})
        self.cli("check", code=1)

    def test_remote_engine(self):
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            listener.setblocking(False)
            host = f"tcp://127.0.0.1:{listener.getsockname()[1]}"
            output = self.command("env", "-u", "DOCKER_CONTEXT", f"DOCKER_HOST={host}",
                                  "bash", "lab.sh", "start", LAB, code=2)
            self.assertIn("локальный Docker", output)
            self.assertFalse((self.package / ".state/attempt.json").exists())
            with self.assertRaises(BlockingIOError):
                listener.accept()

            config = f"DOCKER_CONFIG={self.root}/docker-config"
            self.command("env", config, "docker", "context", "create", "remote",
                         "--docker", f"host={host}")
            output = self.command("env", config, "DOCKER_CONTEXT=remote",
                                  "bash", "lab.sh", "start", LAB, code=2)
            self.assertIn("локальный Docker", output)
            with self.assertRaises(BlockingIOError):
                listener.accept()

    def test_busy_port(self):
        with socket.socket() as listener:
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind(("127.0.0.1", 18080))
            listener.listen()
            self.assertIn("18080", self.cli("start", code=2))
            self.assertFalse((self.package / ".state/attempt.json").exists())
            with socket.create_connection(listener.getsockname(), timeout=1):
                pass

    def test_lifecycle(self):
        self.addCleanup(self.cli, "destroy")
        output = self.cli("start")
        self.assertIn("Штатная работа подтверждена", output)
        self.assertIn("Симптом воспроизведён", output)
        self.assertIn("docker compose", output)
        self.assertNotIn(self.cli("hint").strip(), output)
        self.cli("status")
        self.incident()
        self.assertEqual(self.request("/api/health", port=13000)[2]["database"], "ok")
        targets = self.request("/api/v1/targets", port=19090)[2]["data"]["activeTargets"]
        for api in ("api-a", "api-b"):
            self.assertTrue(any(api in t["scrapeUrl"] and t["health"] == "up"
                                for t in targets), targets)

        self.command("bash", f"labs/{LAB}/tests/shortcut.sh")
        replies = [self.request("/orders/seed-1") for _ in range(8)]
        self.assertEqual({s for s, _, _ in replies}, {200})
        self.assertEqual(len({name for _, name, _ in replies}), 1)
        self.cli("check", code=1)

        self.cli("reset")
        self.incident()
        self.command("bash", f"labs/{LAB}/solution/solve.sh")
        for _ in range(2):
            self.cli("check")
        project = json.loads((self.package / ".state/attempt.json").read_text())["name"]
        for service in ("prometheus", "grafana"):
            container = self.command("docker", "ps", "-q", "--filter",
                                     f"label=com.docker.compose.project={project}", "--filter",
                                     f"label=com.docker.compose.service={service}").strip()
            self.command("docker", "pause", container)
            try:
                self.assertIn(f"[-] {service}", self.cli("check", code=1))
            finally:
                self.command("docker", "unpause", container)
        self.cli("check")
        status, _, created = self.request("/orders", b'{"item":"coffee"}')
        self.assertEqual(status, 201)
        self.assertEqual(created["item"], "coffee")
        self.cli("start")
        self.cli("check")
        for order in (created, {"id": "seed-1", "item": "tea"}, {"id": "seed-2", "item": "coffee"}):
            replicas = set()
            for _ in range(8):
                status, replica, body = self.request("/orders/" + order["id"])
                self.assertEqual((status, body), (200, order))
                replicas.add(replica)
            self.assertEqual(replicas, {"api-a", "api-b"})

        # Losing a seed must fail even when both replicas are reachable.
        deletion = Request("http://127.0.0.1:18080/orders/seed-1", method="DELETE")
        with urlopen(deletion, timeout=2) as response:
            self.assertEqual(response.status, 204)
        self.cli("check", code=1)

        self.cli("reset")
        self.incident()
        statuses = {self.request("/orders/" + created["id"])[0] for _ in range(4)}
        self.assertEqual(statuses, {404, 502})
        self.cli("destroy")
        self.cli("destroy")
        self.cli("check", code=2)

    def test_interrupted_start(self):
        unrelated = self.command("docker", "volume", "create").strip()
        self.addCleanup(self.command, "docker", "volume", "rm", unrelated)
        self.addCleanup(self.cli, "destroy")
        state = self.package / ".state/attempt.json"
        with subprocess.Popen(["bash", "lab.sh", "start", LAB], cwd=self.root,
                              start_new_session=True, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True) as process:
            try:
                deadline = time.monotonic() + 300
                while time.monotonic() < deadline and process.poll() is None:
                    if state.exists() and state.stat().st_size:
                        project = json.loads(state.read_text())["name"]
                        label = f"label=com.docker.compose.project={project}"
                        if self.command("docker", "ps", "-aq", "--filter", label).strip():
                            break
                    time.sleep(0.1)
                else:
                    self.fail("Не удалось прервать запуск после создания контейнера")
                os.killpg(process.pid, signal.SIGINT)
                output, _ = process.communicate(timeout=45)
                self.assertNotEqual(process.returncode, 0, output)
            finally:
                if process.poll() is None:
                    os.killpg(process.pid, signal.SIGKILL)
        self.cli("destroy")
        for kind in ("container", "network", "volume"):
            flags = ["-a"] if kind == "container" else []
            self.assertFalse(self.command("docker", kind, "ls", *flags, "-q", "--filter", label).strip())
        self.command("docker", "volume", "inspect", unrelated)
        self.cli("start")
        self.incident()


if __name__ == "__main__":
    unittest.main()
