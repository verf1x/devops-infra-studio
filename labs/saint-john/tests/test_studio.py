import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
BASH = shutil.which("bash") or "bash"
git = shutil.which("git")
if os.name == "nt" and git:
    git_bash = Path(git).resolve().parents[1] / "bin/bash.exe"
    if git_bash.exists():
        BASH = str(git_bash)
PS = shutil.which("powershell") or shutil.which("pwsh")
SHELLS = {"bash": [BASH, "lab.sh"]}
if PS:
    SHELLS["powershell"] = [PS, "-NoProfile", "-File", "lab.ps1"]
POWERSHELL_OR_BASH = "powershell" if PS else "bash"


class Studio(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for file in ROOT.glob("lab.*"):
            shutil.copy(file, self.root)
        shutil.copytree(ROOT / "labs", self.root / "labs", ignore=shutil.ignore_patterns(".state"))

    def cli(self, shell, action, *options, code=0, lab_id="saint-john", **env):
        args = [action] + ([] if action == "list" else [lab_id]) + list(options)
        result = subprocess.run(SHELLS[shell] + args, cwd=self.root, env={**os.environ, **env},
                                capture_output=True, encoding="utf-8", errors="replace", timeout=180)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, code, output)
        return output

    def start(self, action="start", shell="bash"):
        if action == "start":
            self.addCleanup(self.cli, shell, "destroy")
        output = self.cli(shell, action)
        self.assertIn("/lab-data/logs/events.log", output)
        if action == "reset":
            self.assertIn("потеряны", output)
        match = re.search(r"docker exec -it --user learner (\S+) sh", output)
        assert match is not None, output
        return match[1]

    def test_lifecycle(self):
        name = self.start()
        self.assertIn(name, self.cli(POWERSHELL_OR_BASH, "status"))
        details = json.loads(subprocess.check_output(["docker", "inspect", name]))[0]
        self.assertEqual(details["HostConfig"]["NetworkMode"], "none")
        self.assertEqual([m["Type"] for m in details["Mounts"]], ["volume"])
        session = subprocess.Popen(["docker", "exec", "-u", "learner", name, "sleep", "180"])
        self.addCleanup(session.kill)
        new = self.start("reset")
        self.assertNotEqual(name, new)
        session.wait(timeout=10)
        subprocess.check_call(["docker", "rm", "-f", new])
        self.cli("bash", "destroy")
        self.cli("bash", "destroy")
        volumes = subprocess.check_output(["docker", "volume", "ls", "-q"]).decode()
        self.assertNotIn(new, volumes)
        self.assertNotIn(name, volumes)
        self.assertNotIn(new, self.start())

    def test_foreign_volume(self):
        name = self.start()
        subprocess.check_call(["docker", "rm", "-f", name])
        volume = name + "-journal"
        subprocess.check_call(["docker", "volume", "rm", volume])
        subprocess.check_call(["docker", "volume", "create", volume])
        self.addCleanup(subprocess.check_call, ["docker", "volume", "rm", volume])
        self.assertIn("Принадлежность", self.cli("bash", "destroy", code=2))
        self.assertIn(volume, subprocess.check_output(["docker", "volume", "ls", "-q"]).decode())

    def test_catalog(self):
        env = {"DOCKER_HOST": "tcp://127.0.0.1:1", "DOCKER_CONTEXT": ""}
        hint = self.cli("bash", "hint", **env).strip()
        self.assertTrue(hint)
        self.assertEqual(self.cli(POWERSHELL_OR_BASH, "hint", **env).strip(), hint)
        for shell in SHELLS:
            output = self.cli(shell, "list", **env)
            for word in ["saint-john", "Saint John", "журнала", "compose", "128", "100"]:
                self.assertIn(word, output)
            self.assertNotIn(hint, output)
            self.assertNotIn("log-writer", output)
        manifest = self.root / "labs/saint-john/lab.yaml"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data.pop("hint", None)
        manifest.write_text(json.dumps(data))
        self.assertIn("Подсказки нет", self.cli("bash", "hint", **env))

    def test_versioned_package(self):
        package = self.root / "labs/sample"
        runner = package / "infra/local/run.py"
        runner.parent.mkdir(parents=True)
        runner.write_text("import sys\nprint('sample', sys.argv[1])\n")
        manifest = {
            "id": "sample", "spec_version": 2, "title": "Пример", "goal": "Найдите ошибку.",
            "providers": {"local": {"tools": "demo", "hosts": ["Linux"], "architectures": ["x86_64"],
                                    "memory_mib": 64, "disk_mib": 10, "ports": [], "verified": []}},
        }
        (package / "lab.yaml").write_text(json.dumps(manifest))
        spec = package / "spec.md"
        spec.write_text("---\nversion: 2\nstatus: approved\n---\n")
        for shell in SHELLS:
            self.assertIn("sample", self.cli(shell, "list"))
            self.assertIn("sample start", self.cli(shell, "start", lab_id="sample"))

        def refused(contents):
            spec.write_text(contents)
            for shell in SHELLS:
                for action in ("start", "reset"):
                    with self.subTest(spec=contents, shell=shell, action=action):
                        self.assertIn("spec.md", self.cli(shell, action, lab_id="sample", code=2))

        for header in ("version: 3\nstatus: approved", "version: 2\nstatus: draft"):
            refused(f"---\n{header}\n---\n")
            for shell in SHELLS:
                self.assertIn("sample destroy", self.cli(shell, "destroy", lab_id="sample"))

        del manifest["spec_version"]
        (package / "lab.yaml").write_text(json.dumps(manifest))
        refused("---\nversion: 2\nstatus: approved\n---\n")
        refused("# Sample\n")

    def learner(self, name, command):
        return subprocess.check_output(
            ["docker", "exec", "-u", "learner", name, "sh", "-ec", command], timeout=15)

    def test_check(self):
        self.assertIn("недоступна", self.cli("bash", "check", code=2))
        name = self.start()
        self.assertIn("[-] Размер", self.cli(POWERSHELL_OR_BASH, "check", code=1))
        solution = (ROOT / "labs/saint-john/solution/solve.sh").read_text(encoding="utf-8")
        self.learner(name, solution)
        for shell in SHELLS:
            self.assertIn("Зачёт", self.cli(shell, "check"))
        self.assertIn(name, self.cli("bash", "start"))
        self.assertIn("Зачёт", self.cli("bash", "check"))
        self.learner(name, "cd /lab-data/logs; cp events.log copy; mv events.log old; mv copy events.log")
        self.assertIn("исходный файл", self.cli("bash", "check", code=1))
        self.learner(name, "cd /lab-data/logs; rm events.log")
        self.assertIn("исходный файл", self.cli("bash", "check", code=1))
        self.learner(name, "cd /lab-data/logs; mv old events.log; : > events.log")
        self.assertIn("начальные записи", self.cli("bash", "check", code=1))
        name = self.start("reset")
        self.assertIn("[-] Размер", self.cli("bash", "check", code=1))
        subprocess.check_call(["docker", "exec", name, "mv", "/lab-data/original/initial", "/tmp/initial"])
        self.cli("bash", "check", code=2)
        subprocess.check_call(["docker", "stop", "-t", "1", name])
        self.cli("bash", "check", code=2)
        self.assertIn("остановлен", self.cli("bash", "status"))

    def test_interrupted_start(self):
        compose = self.root / "labs/saint-john/infra/compose/compose.yaml"
        source = compose.read_text()
        # Force a real Compose failure after the volume and container are created.
        compose.write_text(source.replace('"/run/ready"', '"/never-ready"').replace("retries: 12", "retries: 1"))
        self.addCleanup(self.cli, "bash", "destroy")
        self.assertIn("destroy", self.cli("bash", "start", code=2))
        for action in ("status", "start"):
            self.assertIn("не готов", self.cli("bash", action, code=2))
        self.cli(POWERSHELL_OR_BASH, "destroy")
        compose.write_text(source)
        self.start()
        self.cli("bash", "check", code=1)

    def test_requirements(self):
        # Isolate PATH and simulate only the external Docker CLI.
        path_env = str(self.root)
        if os.name == "nt":
            path_env += os.pathsep + str(Path(sys.executable).parent)
        else:
            for cmd in ("python", "python3"):
                (self.root / cmd).symlink_to(sys.executable)
            (self.root / "dirname").symlink_to(shutil.which("dirname") or "/usr/bin/dirname")

        def refused(message, *args):
            for shell in SHELLS:
                self.assertIn(message, self.cli(shell, "start", *args, code=2, PATH=path_env))
                self.assertFalse((self.root / "labs/saint-john/.state/attempt.json").exists())
                self.assertFalse((self.root / "labs/saint-john/unexpected-up").exists())

        def fake(info):
            path = self.root / ("docker.cmd" if os.name == "nt" else "docker")
            code = 'if "%1"=="compose" (echo 2.34.0) else (echo ' + info + ')'
            if os.name != "nt":
                code = 'if [ "$1" = compose ]; then echo 2.34.0; else echo \'' + info + '\'; fi'
            guard = ('@echo off\nif "%2"=="-p" echo up > unexpected-up\n' if os.name == "nt"
                     else '#!/bin/sh\nif [ "$2" = -p ]; then echo up > unexpected-up; fi\n')
            path.write_text(guard + code)
            path.chmod(0o755)
            return path

        refused("compose", "--provider", "vmware")
        refused("команда docker")
        path = fake("")
        path.write_text("@exit /b 1" if os.name == "nt" else "#!/bin/sh\nexit 1")
        refused("Compose")
        info = '{"ID":"test","OSType":"linux","Architecture":"x86_64","MemTotal":1}'
        path.write_text(('@echo off\nif "%1"=="compose" (echo 2.34.0) else (echo denied 1>&2 & exit /b 1)'
                         if os.name == "nt" else '#!/bin/sh\nif [ "$1" = compose ]; then echo 2.34.0; else echo denied >&2; exit 1; fi'))
        refused("прав")
        fake(info.replace("x86_64", "unknown"))
        refused("Архитектура")
        fake(info)
        refused("памяти")
        manifest = self.root / "labs/saint-john/lab.yaml"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        requirements = data["providers"]["compose"]
        fake(info.replace(":1}", ":999999999}"))
        requirements["disk_mib"] = 10**12
        manifest.write_text(json.dumps(data))
        refused("диске")
        requirements["disk_mib"] = 1
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            sock.listen()
            requirements["ports"] = [sock.getsockname()[1]]
            manifest.write_text(json.dumps(data))
            refused("порт")

    def test_engine_offline(self):
        output = self.cli("bash", "start", code=2, DOCKER_HOST="tcp://127.0.0.1:1", DOCKER_CONTEXT="")
        self.assertIn("Docker Engine", output)

    def test_start(self):
        name = self.start(shell=POWERSHELL_OR_BASH)
        self.assertEqual(subprocess.check_output(["docker", "exec", "-u", "learner", name, "id", "-un"]), b"learner\n")
        self.assertIn(name, self.cli("bash", "start"))
        size = "stat -c %s /lab-data/logs/events.log"
        before = int(self.learner(name, size))
        self.assertGreater(int(self.learner(name, "sleep 2; " + size)), before)


if __name__ == "__main__":
    unittest.main()
