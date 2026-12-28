import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
LAB = "orders-gateway"


class Gateway(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        for file in ROOT.glob("lab.*"):
            shutil.copy(file, self.root)
        shutil.copytree(ROOT / "labs", self.root / "labs",
                        ignore=shutil.ignore_patterns(".state", "__pycache__"))
        self.lab = self.root / "labs" / LAB
        self.addCleanup(self.cleanup_vm)

    def cleanup_vm(self):
        if (self.lab / ".state/attempt.json").exists():
            self.cli("destroy")
        shutil.rmtree(self.root)

    def cli(self, action, code=0, **env):
        args = [] if action == "list" else [LAB]
        proc = subprocess.run(["powershell", "-NoProfile", "-File", "lab.ps1", action, *args],
                              cwd=self.root, env={**os.environ, **env}, timeout=1800,
                              capture_output=True, encoding="utf-8", errors="replace")
        output = proc.stdout + proc.stderr
        self.assertEqual(proc.returncode, code, output)
        return output

    def test_catalog(self):
        self.assertIn(LAB, self.cli("list"))
        self.assertNotIn(self.cli("hint").strip(), self.cli("list"))
        self.cli("check", 2)
        self.cli("destroy")

    def test_missing_image(self):
        output = self.cli("start", 2, STUDIO_IMAGE_DIR=str(self.root))
        self.assertIn("vmdk", output)
        self.assertFalse((self.lab / ".state/attempt.json").exists())

    def ssh(self, entry, script):
        return subprocess.run(entry + ["sh -es"], input=script.encode(), cwd=self.root,
                              capture_output=True, check=True, timeout=90).stdout.decode()

    @unittest.skipUnless(os.getenv("STUDIO_TEST_PROVIDER") == "vmware", "Нужна VMware")
    def test_partial(self):
        for script, marker in (("install.sh", "зависимости"), ("start.sh", "штатная работа")):
            path = self.lab / "scripts" / script
            original = path.read_bytes()
            path.write_bytes(b"exit 3\n")
            output = self.cli("start", 2)
            self.assertIn(marker, output)
            if script == "start.sh":
                self.assertIn("База данных готова", output)
            self.cli("destroy")
            self.cli("destroy")
            self.assertFalse((self.lab / ".state/attempt.json").exists())
            path.write_bytes(original)

    @unittest.skipUnless(os.getenv("STUDIO_TEST_PROVIDER") == "vmware", "Нужна VMware")
    def test_lifecycle(self):
        image = Path(os.environ["STUDIO_IMAGE_DIR"]) / "ubuntu-24.04-server-cloudimg-amd64.vmdk"
        output = self.cli("start")
        self.addCleanup(self.cli, "destroy")
        self.assertIn("Штатная работа подтверждена", output)
        entry = output.splitlines()[-1].split()
        self.assertIn(entry[2], self.cli("status"))
        self.assertIn("learner", self.ssh(entry, "id -un"))
        self.assertIn("502", self.ssh(entry, "curl -so /dev/null -w '%{http_code}' http://127.0.0.1:8080/orders/seed-1"))
        self.assertIn("[-] Исходный заказ", self.cli("check", 1))
        # A page with the right seed data alone cannot demonstrate write-through.
        self.ssh(entry, """sudo tee /etc/nginx/conf.d/orders.conf >/dev/null <<'END'
server { listen 127.0.0.1:8080; location / { return 200 '{"id":"seed-1","item":"tea"}'; } }
END
sudo systemctl reload nginx
sleep 1""")
        partial = self.cli("check", 1)
        self.assertIn("[+] Исходный заказ", partial)
        self.assertIn("[-] Создание и чтение", partial)
        reset = self.cli("reset")
        self.assertNotIn(entry[2], reset)
        entry = reset.splitlines()[-1].split()
        self.ssh(entry, (self.lab / "solution/solve.sh").read_text())
        self.cli("check")
        self.cli("check")
        self.assertIn(entry[2], self.cli("start"))
        self.cli("check")
        self.ssh(entry, "cd /opt/orders && sudo docker compose stop prometheus")
        self.assertIn("[-] Метрики", self.cli("check", 1))
        reset = self.cli("reset")
        self.assertNotIn(entry[2], reset)
        self.assertIn("HTTP 502", reset)
        entry = reset.splitlines()[-1].split()
        self.assertIn("502", self.ssh(entry, "curl -so /dev/null -w '%{http_code}' http://127.0.0.1:8080/orders/seed-1"))
        self.assertIn("[-] Исходный заказ", self.cli("check", 1))
        self.cli("destroy")
        self.cli("destroy")
        self.cli("check", 2)
        self.assertFalse((self.lab / ".state/attempt.json").exists())
        with image.open("rb") as stream:
            digest = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        self.assertEqual(digest.hexdigest(), json.loads((self.lab / "lab.yaml").read_text(encoding="utf-8"))["images"]["vmdk"])


if __name__ == "__main__":
    unittest.main()
