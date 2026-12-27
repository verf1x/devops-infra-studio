import hashlib
import json
import os
import platform
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
BASH = shutil.which("bash")
git = shutil.which("git")
if os.name == "nt" and git:
    candidate = Path(git).parents[1] / "bin/bash.exe"
    if candidate.exists():
        BASH = str(candidate)
PS = shutil.which("powershell") or shutil.which("pwsh")
SHELLS = []
if PS:
    SHELLS.append([PS, "-NoProfile", "-File", "lab.ps1"])
if BASH:
    SHELLS.append([BASH, "lab.sh"])


class Fixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(dir=ROOT / ".evidence" if (ROOT / ".evidence").is_dir() else None))
        self.addCleanup(self.cleanup_copy)
        for file in ROOT.glob("lab.*"):
            shutil.copy(file, self.root)
        self.lab = self.root / "labs/linux-service"
        shutil.copytree(ROOT / "labs/linux-service", self.lab,
                        ignore=shutil.ignore_patterns(".state", "__pycache__"))
        self.env = {**os.environ, "STUDIO_IMAGE_DIR": str(self.root)}
        self.assertTrue(SHELLS)

    def cleanup_copy(self):
        if (self.lab / ".state/attempt.json").exists():
            self.fail(f"Очистка ВМ не подтверждена. Сохранена копия {self.root}")
        shutil.rmtree(self.root)

    def cli(self, action, *options, shell=None, code=0, stdin=subprocess.DEVNULL):
        args = [action] + ([] if action == "list" else ["linux-service"]) + list(options)
        if os.getenv("STUDIO_TEST_PROVIDER"):
            print(f"  {action} {options}", flush=True)
        result = subprocess.run((shell or SHELLS[0]) + args, cwd=self.root, env=self.env,
                                stdin=stdin, capture_output=True, encoding="utf-8",
                                errors="replace", timeout=1000)
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, code, output)
        return output


class Commands(Fixture):
    def virtualbox_stub(self):
        self.env["PATH"] = str(self.root) + os.pathsep + os.environ["PATH"]
        stub = self.root / ("VBoxManage.cmd" if os.name == "nt" else "VBoxManage")
        stub.touch(mode=0o755)
        return stub

    def test_virtualbox_preflight(self):
        stub = self.virtualbox_stub()
        (self.root / "ubuntu-24.04-server-cloudimg-amd64.vmdk").write_bytes(b"wrong image")
        for version, hw, reason in [
            ("6.1.50r161033", "yes", "VirtualBox 7"),
            ("7.0.16_Ubuntur162802", "no", "аппаратной виртуализации"),
            ("7.1.8r168469", "yes", "SHA-256"),
        ]:
            info = f"Processor supports HW virtualization: {hw}"
            if os.name == "nt":
                stub.write_text(f'@echo off\nif "%1"=="--version" (echo {version}) else (echo {info})\n')
            else:
                stub.write_text(f'#!/bin/sh\nif [ "$1" = --version ]; then echo {version}; else echo "{info}"; fi\n')
            for shell in SHELLS:
                with self.subTest(version=version, shell=shell[0]):
                    out = self.cli("start", "--provider", "virtualbox", shell=shell, code=2)
                    self.assertIn(reason, out)
                    self.assertNotIn("vmware", out)
                    self.assertFalse((self.lab / ".state/attempt.json").exists())

    def test_virtualbox_catalog(self):
        for shell in SHELLS:
            lines = self.cli("list", shell=shell).splitlines()
            box = [line for line in lines if line.strip().startswith("virtualbox —")]
            self.assertEqual(len(box), 1)
            self.assertIn("1 vCPU на Windows, 2 vCPU на Linux и macOS", box[0])

    def test_workstation(self):
        for shell in SHELLS:
            lines = self.cli("list", shell=shell).splitlines()
            workstation = [line for line in lines if line.strip().startswith("vmware —")]
            self.assertEqual(len(workstation), 1)
            self.assertIn("VMware Workstation", workstation[0])
            self.assertIn("Windows 11 Pro 26H2 x86-64, VMware Workstation 25.0.0 build-24995812", workstation[0])
            out = self.cli("start", "--provider", "vmware", shell=shell, code=2)
            self.assertIn("vmware", out.lower())
            self.assertNotIn("Docker", out)
            self.assertNotIn("VirtualBox", out)
            self.assertFalse((self.lab / ".state/attempt.json").exists())

    def hyperv_module(self):
        module = self.root / "Hyper-V/Hyper-V.psm1"
        module.parent.mkdir()
        # Windows can prefer the installed Hyper-V module during command discovery.
        # Import the fixture explicitly in the isolated script, after its param block.
        script = self.lab / "infra/hyperv.ps1"
        params, body = script.read_text(encoding="utf-8-sig").split("\n", 1)
        self.env["STUDIO_TEST_MODULE"] = str(module)
        script.write_text(params + "\nImport-Module -Name $env:STUDIO_TEST_MODULE -ErrorAction Stop\n"
                          + body, encoding="utf-8-sig")
        return module

    @unittest.skipUnless(os.name == "nt", "Нужен Windows PowerShell")
    def test_hyperv_preflight(self):
        module = self.hyperv_module()
        for host, message, unrelated in [
            ("throw 'denied'", "Get-VMHost", "Default Switch"),
            ("return 1", "Default Switch", "Get-VMHost"),
        ]:
            with self.subTest(message=message):
                module.write_text(f"function Get-VMHost {{ {host} }}\nfunction Get-VMSwitch {{}}")
                out = self.cli("start", "--provider", "hyperv", shell=SHELLS[0], code=2)
                self.assertIn(message, out)
                self.assertNotIn(unrelated, out)
                self.assertFalse((self.lab / ".state/attempt.json").exists())

    def hyperv_attempt(self, ready):
        uid = "8d88d198-8e44-4c5f-887f-03dfa6809164"
        work = self.lab / ".state" / uid
        work.mkdir(parents=True)
        record = work.parent / "attempt.json"
        record.write_text(json.dumps({"provider": "hyperv", "id": uid, "ready": ready}))
        self.addCleanup(record.unlink, missing_ok=True)
        (work / "owner").write_text("hyperv:" + uid)
        module = self.hyperv_module()
        self.env["VM_PATH"] = str(work / ("studio-" + uid))
        self.env["VM_NAME"] = "studio-" + uid
        return module, work

    @unittest.skipUnless(os.name == "nt", "Нужен Windows PowerShell")
    def test_hyperv_address_without_kvp(self):
        module, work = self.hyperv_attempt(ready=True)
        module.write_text("""
function Get-VM { [pscustomobject]@{Name=$env:VM_NAME; Path=$env:VM_PATH; State='Running'} }
function Get-VMNetworkAdapter { [pscustomobject]@{MacAddress='00155D010203'; IPAddresses=@()} }
function Get-NetNeighbor {
    [pscustomobject]@{LinkLayerAddress='00-15-5D-01-02-04'; IPAddress='172.20.1.4'}
    [pscustomobject]@{LinkLayerAddress='00-15-5D-01-02-03'; IPAddress='172.20.1.3'}
}
""")
        self.assertIn("ssh -F", self.cli("status"))
        self.assertIn("HostName 172.20.1.3", (work / "ssh.config").read_text(encoding="utf-8"))

    @unittest.skipUnless(os.name == "nt", "Нужен Windows PowerShell")
    def test_hyperv_renamed_vm(self):
        module, work = self.hyperv_attempt(ready=False)
        module.write_text("function Get-VM { [pscustomobject]@{Name='renamed'; Path=$env:VM_PATH} }")
        out = self.cli("destroy", code=2)
        self.assertIn("Принадлежность", out)
        self.assertTrue((work.parent / "attempt.json").exists())
        self.assertTrue((work / "owner").exists())

    def test_virtualbox_architecture(self):
        manifest = self.lab / "lab.yaml"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["providers"]["virtualbox"]["architectures"] = ["unsupported"]
        manifest.write_text(json.dumps(data))
        stub = self.virtualbox_stub()
        stub.write_text("@echo unexpected-probe 1>&2\n@exit /b 1" if os.name == "nt"
                        else "#!/bin/sh\necho unexpected-probe >&2\nexit 1")
        for shell in SHELLS:
            out = self.cli("start", "--provider", "virtualbox", shell=shell, code=2)
            self.assertIn("unsupported", out)
            self.assertNotIn("unexpected-probe", out)
            self.assertFalse((self.lab / ".state/attempt.json").exists())

    def test_select(self):
        for shell in SHELLS:
            out = self.cli("start", shell=shell, code=2)
            for name in ("vmware", "virtualbox", "kvm", "hyperv", "fusion", "parallels"):
                self.assertIn(name, out)
            self.assertNotIn("Docker", out)
            self.assertFalse((self.lab / ".state/attempt.json").exists())
            self.assertIn("недоступна", self.cli("check", shell=shell, code=2))

    def provider_fixture(self):
        # A temporary catalog and CLI stubs prevent creating any real machines.
        manifest = self.lab / "lab.yaml"
        data = json.loads(manifest.read_text(encoding="utf-8"))
        for key in ("vmware", "virtualbox"):
            data["providers"][key]["hosts"] = [platform.system()]
        data["providers"] = {key: data["providers"][key] for key in ("vmware", "virtualbox")}
        for tool in ("vmrun", "vmware-vdiskmanager"):
            cmd = self.root / (tool + ".cmd" if os.name == "nt" else tool)
            cmd.write_text("@exit /b 0" if os.name == "nt" else "#!/bin/sh\nexit 0")
            cmd.chmod(0o755)
        box = self.virtualbox_stub()
        box.write_text("@echo 7.1.8r168469" if os.name == "nt" else "#!/bin/sh\necho 7.1.8r168469\n")
        return manifest, data

    def test_terminal_choice(self):
        if sys.platform == "win32" or not BASH:
            self.skipTest("Нужен псевдотерминал и Bash")
        manifest, data = self.provider_fixture()
        image = self.root / "ubuntu-24.04-server-cloudimg-amd64.vmdk"
        image.write_bytes(b"fixture")
        data["images"]["vmdk"] = hashlib.sha256(image.read_bytes()).hexdigest()
        manifest.write_text(json.dumps(data))
        # Stop at the first disk operation, before launching a guest.
        (self.root / "vmware-vdiskmanager").write_text("#!/bin/sh\nexit 3\n")
        (self.root / "VBoxManage").write_text(
            '#!/bin/sh\n[ "$1" = clonemedium ] && exit 3\necho 7.1.8r168469\n')
        record = self.lab / ".state/attempt.json"
        for answer, provider in [("0", None), ("2", "virtualbox"), ("vmware", "vmware")]:
            master, slave = os.openpty()
            try:
                os.write(master, (answer + "\n").encode())
                result = subprocess.run([BASH, "lab.sh", "start", "linux-service"], cwd=self.root,
                                        env=self.env, stdin=slave, stdout=slave, stderr=subprocess.PIPE,
                                        timeout=30)
                self.assertEqual(result.returncode, 2, result.stderr)
                if provider is None:
                    self.assertIn("не выбран", result.stderr.decode())
                    self.assertFalse(record.exists())
                else:
                    self.assertEqual(json.loads(record.read_text())["provider"], provider)
                    self.cli("destroy")
            finally:
                os.close(master)
                os.close(slave)

    def test_multiple(self):
        manifest, data = self.provider_fixture()
        probe = self.root / ("vmrun.cmd" if os.name == "nt" else "vmrun")
        ok = probe.read_text()
        probe.write_text("@echo vmrun-unavailable 1>&2\n@exit /b 1" if os.name == "nt"
                         else "#!/bin/sh\necho vmrun-unavailable >&2\nexit 1")
        for shell in SHELLS:
            out = self.cli("start", "--provider", "vmware", shell=shell, code=2)
            self.assertIn("vmrun-unavailable", out)
            self.assertNotIn("virtualbox", out)
        probe.write_text(ok)
        image = self.root / "ubuntu-24.04-server-cloudimg-amd64.vmdk"
        image.write_bytes(b"fixture")
        manifest.write_text(json.dumps(data))
        self.assertIn("SHA-256", self.cli("start", "--provider", "vmware", code=2))
        data["images"]["vmdk"] = hashlib.sha256(b"fixture").hexdigest()
        manifest.write_text(json.dumps(data))
        for shell in SHELLS:
            out = self.cli("start", shell=shell, code=2)
            self.assertIn("--provider vmware", out)
            self.assertIn("--provider virtualbox", out)
            self.assertNotIn("--provider hyperv", out)
        self.assertFalse((self.lab / ".state/attempt.json").exists())

        # Only one compatible host remains. Stop at the disk conversion boundary.
        data["providers"]["virtualbox"]["hosts"] = ["unsupported"]
        manifest.write_text(json.dumps(data))
        converter = self.root / ("vmware-vdiskmanager.cmd" if os.name == "nt" else "vmware-vdiskmanager")
        converter.write_text("@exit /b 3" if os.name == "nt" else "#!/bin/sh\nexit 3")
        out = self.cli("start", code=2)
        self.assertIn("vmware-vdiskmanager", out)
        self.assertIn("destroy", out)
        self.assertIn("vmware", self.cli("start", "--provider", "virtualbox", code=2))
        self.cli("destroy")
        self.cli("destroy")
        self.assertEqual(image.read_bytes(), b"fixture")
        self.assertFalse((self.lab / ".state/attempt.json").exists())

    @unittest.skipUnless(platform.system() == "Linux", "KVM доступен на Linux")
    def test_kvm_foreign_disk(self):
        uid = "8d88d198-8e44-4c5f-887f-03dfa6809164"
        work = self.lab / ".state" / uid
        work.mkdir(parents=True)
        (work / "owner").write_text("kvm:" + uid)
        record = work.parent / "attempt.json"
        record.write_text(json.dumps({"provider": "kvm", "id": uid}))
        self.addCleanup(record.unlink, missing_ok=True)
        self.env["PATH"] = str(self.root) + os.pathsep + os.environ["PATH"]
        virsh = self.root / "virsh"
        virsh.write_text(f"""#!/bin/sh
case "$3" in
  list) echo {uid} ;;
  domname) echo studio-{uid} ;;
  domblklist) echo "vda {work}/disk.qcow2.backup" ;;
  dumpxml) echo '<domain><devices><disk device="disk"><source file="{work}/disk.qcow2.backup"/></disk></devices></domain>' ;;
  destroy|undefine) touch "{self.root}/removed" ;;
  *) exit 1 ;;
esac
""")
        virsh.chmod(0o755)
        self.assertIn("Принадлежность", self.cli("destroy", code=2))
        self.assertFalse((self.root / "removed").exists())
        self.assertTrue(record.exists())

    def test_virtualbox_foreign_disk(self):
        uid = "8d88d198-8e44-4c5f-887f-03dfa6809164"
        name = "studio-" + uid
        work = self.lab / ".state" / uid
        work.mkdir(parents=True)
        (work / "owner").write_text("virtualbox:" + uid)
        record = work.parent / "attempt.json"
        record.write_text(json.dumps({"provider": "virtualbox", "id": uid, "port": 12345}))
        self.addCleanup(record.unlink, missing_ok=True)
        info = self.lab / "info.txt"
        base = (f'name="{name}"\nCfgFile="{work / name / (name + ".vbox")}"\n'
                'VMState="running"\nstoragecontrollername0="IDE"\n')
        stub = self.virtualbox_stub()
        if os.name == "nt":
            stub.write_text(f'@echo off\nif "%1"=="list" (echo {uid}& exit /b 0)\n'
                            'if "%1"=="showvminfo" (type info.txt & exit /b 0)\n'
                            'echo modified>modified\n')
        else:
            stub.write_text(f'#!/bin/sh\ncase "$1" in\nlist) echo {uid};;\n'
                            'showvminfo) cat info.txt;;\n*) touch modified;;\nesac\n')
        for extra in [f'"IDE-0-0"="{work}/disk.vdi.backup"',
                      'storagecontrollername1="Extra=SATA"\n"Extra=SATA-0-0"="/tmp/other.vdi"']:
            info.write_text(base + extra + "\n")
            for shell in SHELLS:
                self.assertIn("Принадлежность", self.cli("destroy", code=2, shell=shell))
                self.assertFalse((self.lab / "modified").exists())
                self.assertTrue(record.exists())

    def test_foreign_attempt(self):
        state = self.lab / ".state"
        state.mkdir()
        uid = "8d88d198-8e44-4c5f-887f-03dfa6809164"
        (state / "attempt.json").write_text(json.dumps({"provider": "virtualbox", "id": uid}))
        directory = state / uid
        directory.mkdir()
        marker = directory / "owner"
        marker.write_text("foreign")
        for action in ("reset", "destroy"):
            self.assertIn("принадлежность", self.cli(action, code=2))
            self.assertEqual(marker.read_text(), "foreign")
        (state / "attempt.json").unlink()  # Synthetic record, no VM was registered.

    def test_interrupted_cleanup(self):
        state = self.lab / ".state"
        state.mkdir()
        record = state / "attempt.json"
        record.write_text(json.dumps({"provider": "virtualbox", "detached": True,
                                      "id": "8d88d198-8e44-4c5f-887f-03dfa6809164"}))
        try:
            self.cli("destroy")
            self.assertFalse(record.exists())
        finally:
            record.unlink(missing_ok=True)


@unittest.skipUnless(os.getenv("STUDIO_TEST_PROVIDER"), "Нужны гипервизор и STUDIO_TEST_PROVIDER")
class RealVM(Fixture):
    def setUp(self):
        super().setUp()
        self.provider = os.environ["STUDIO_TEST_PROVIDER"]
        self.env["STUDIO_IMAGE_DIR"] = os.environ["STUDIO_IMAGE_DIR"]
        if self.provider == "kvm":
            # QEMU needs traversal through mkdtemp's private parent to reach the guest disk.
            self.root.chmod(0o711)
        if self.provider == "virtualbox":
            vbox = shutil.which("VBoxManage")
            if not vbox and os.name == "nt":
                vbox = str(Path(os.environ["ProgramFiles"]) / "Oracle/VirtualBox/VBoxManage.exe")
            if vbox:
                self.addCleanup(self.check_inventory, vbox, self.inventory(vbox))
        self.addCleanup(self.cli, "destroy")

    def inventory(self, vbox):
        return set(subprocess.check_output([vbox, "list", "vms"]).splitlines())

    def check_inventory(self, vbox, before):
        after = self.inventory(vbox)
        self.assertTrue(before <= after, "Изменился набор существующих ВМ")
        self.assertFalse(any(line.startswith(b'"studio-') for line in after - before),
                         "Осталась зарегистрированная ВМ")

    def test_failed_setup(self):
        # Fail after registration and SSH boot in this isolated copy only.
        (self.lab / "scripts/setup.sh").write_text("exit 3\n")
        out = self.cli("start", "--provider", self.provider, code=2)
        self.assertIn("штатная работа", out)
        self.cli("destroy")
        self.assertFalse((self.lab / ".state/attempt.json").exists())
        self.assert_image_intact()

    def test_guest(self):
        output = self.cli("start", "--provider", self.provider)
        self.assertIn("ssh -F", output)
        self.assertIn("studio-ready", output)
        self.assertIn("[-]", self.cli("check", code=1))
        self.assertIn(self.provider, self.cli("status"))
        entry = output.splitlines()[-1].split()
        self.assertIn("learner", self.guest(entry, "id -un"))
        expected = 1 if self.provider == "virtualbox" and platform.system() == "Windows" else 2
        self.assertEqual(self.guest(entry, "nproc").strip(), str(expected))
        self.assertIn(entry[2], self.cli("start", shell=SHELLS[-1]))
        other = "vmware" if self.provider != "vmware" else "virtualbox"
        self.assertIn("destroy", self.cli("start", "--provider", other, code=2))
        self.guest(entry, "sudo -n systemctl start studio-http.service")
        self.assertIn("После перезагрузки", self.cli("check", code=1))
        self.guest(entry, (self.lab / "solution/solve.sh").read_text())
        self.assertIn("Зачёт.", self.cli("check"))
        self.assertIn(entry[2], self.cli("start"))
        self.assertIn("Зачёт.", self.cli("check", shell=SHELLS[-1]))
        reset = self.cli("reset")
        self.assertNotIn(entry[2], reset)
        self.assertIn("потеряны", reset)
        self.cli("check", code=1)
        self.cli("destroy")
        self.cli("destroy")
        self.cli("check", code=2)
        self.assertFalse((self.lab / ".state/attempt.json").exists())
        self.assert_image_intact()

    def assert_image_intact(self):
        data = json.loads((self.lab / "lab.yaml").read_text(encoding="utf-8"))
        suffix = data["providers"][self.provider]["image"]
        image = Path(self.env["STUDIO_IMAGE_DIR"]) / f"ubuntu-24.04-server-cloudimg-amd64.{suffix}"
        with image.open("rb") as stream:
            sha = hashlib.sha256()
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                sha.update(chunk)
        self.assertEqual(sha.hexdigest(), data["images"][suffix])

    def guest(self, entry, script):
        result = subprocess.run(entry + ["sh -es"], input=script.encode(), cwd=self.root,
                                capture_output=True, timeout=60)
        self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
        return result.stdout.decode()


if __name__ == "__main__":
    unittest.main()
