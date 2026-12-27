"""Provision and exercise the VM through its own pinned SSH identity."""
import io
import json
from pathlib import Path
import subprocess
import time

from hosts import LabError, run, tool


def seed(work, hostname="linux-service"):
    import pycdlib
    for name in ("learner", "host"):
        run("ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", name, "-f", work / name)
    host_key = (work / "host.pub").read_text().strip()
    (work / "known_hosts").write_text(f"studio {host_key}\n")
    config = {
        "users": [{"name": "learner", "shell": "/bin/bash", "lock_passwd": True,
                   "sudo": "ALL=(ALL) NOPASSWD:ALL",
                   "ssh_authorized_keys": [(work / "learner.pub").read_text().strip()]}],
        "ssh_pwauth": False,
        "ssh_keys": {"ed25519_private": (work / "host").read_text(), "ed25519_public": host_key},
    }
    if hostname != "linux-service":
        config["manage_etc_hosts"] = "localhost"
    meta = {"instance-id": work.name, "local-hostname": hostname}
    iso = pycdlib.PyCdlib()
    iso.new(vol_ident="CIDATA", rock_ridge="1.09")
    for name, value in [("meta-data", json.dumps(meta)), ("user-data", "#cloud-config\n" + json.dumps(config))]:
        data = value.encode()
        iso.add_fp(io.BytesIO(data), len(data), iso_path="/" + name[:4].upper() + ".;1", rr_name=name)
    iso.write(str(work / "seed.iso"))
    iso.close()
    (work / "host").unlink()
    (work / "seed.iso").chmod(0o600)


def configure(work, address, port):
    path = work / "ssh.config"
    path.write_text(f"""Host studio
    HostName {address}
    Port {port}
    User learner
    IdentitiesOnly yes
    IdentityFile "{work.as_posix()}/learner"
    HostKeyAlias studio
    UserKnownHostsFile "{work.as_posix()}/known_hosts"
    StrictHostKeyChecking yes
    BatchMode yes
    ForwardAgent no
    ConnectTimeout 4
""", encoding="utf-8")


def ssh(work, command, script=None, timeout=45):
    try:
        return subprocess.run([tool("ssh"), "-F", str(work / "ssh.config"), "studio", command],
                              input=(script or "").encode("utf-8"), capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        raise LabError("Гостевая ОС не отвечает по SSH.") from exc


def wait_boot(vm, previous=""):
    deadline = time.monotonic() + 300
    reason = "нет адреса гостя"
    while time.monotonic() < deadline:
        address = vm.address()
        if address:
            configure(vm.work, address, vm.port)
            try:
                result = ssh(vm.work, "test -e /var/lib/cloud/instance/boot-finished && "
                             "cat /proc/sys/kernel/random/boot_id", timeout=12)
            except LabError as exc:
                reason = str(exc)
                time.sleep(2)
                continue
            boot = result.stdout.decode().strip()
            if result.returncode == 255:
                reason = result.stderr.decode(errors="replace").strip().split("\n")[-1][:160]
            elif result.returncode:
                reason = "не завершён cloud-init"
            else:
                reason = "не изменился идентификатор загрузки"
            if result.returncode == 0 and boot and boot != previous:
                return boot
        time.sleep(3)
    raise LabError(f"За 5 минут не подтверждена загрузка гостевой ОС — {reason}.")


def reboot(vm, previous):
    # Return the SSH command before shutdown closes the current connection.
    result = ssh(vm.work, "sudo -n systemd-run --quiet --on-active=2s /usr/bin/systemctl reboot")
    if result.returncode not in (0, 255):
        raise LabError("Не удалось перезагрузить гостевую ОС.")
    return wait_boot(vm, previous)


def probe(work):
    result = ssh(work, "timeout 10s sh -s", Path("scripts/check.sh").read_text())
    if result.returncode not in (0, 1, 124):
        raise LabError("Проверка внутри ВМ недоступна.")
    return result.returncode == 0


def prepare(vm):
    first = wait_boot(vm)
    setup = Path("scripts/setup.sh").read_text()
    if ssh(vm.work, "sudo -n sh -s", setup).returncode or not probe(vm.work):
        raise LabError("Не подтверждена штатная работа HTTP перед упражнением.")
    if ssh(vm.work, "sudo -n sh -s", Path("scripts/incident.sh").read_text()).returncode:
        raise LabError("Не удалось подготовить упражнение.")
    reboot(vm, first)
    if ssh(vm.work, "curl --noproxy '*' -s --max-time 3 http://127.0.0.1:8080/").returncode != 7:
        raise LabError("После загрузки не подтверждён исходный симптом.")


def check(vm):
    ready = ssh(vm.work, "cat /proc/sys/kernel/random/boot_id")
    if ready.returncode or not ready.stdout.decode().strip():
        raise LabError("Проверка недоступна, проверьте SSH и состояние ВМ.")
    if not probe(vm.work):
        print("[-] Служба или HTTP-ответ не соответствуют заданию.\n[ ] Перезагрузка пропущена.\nНет зачёта.")
        return 1
    print("[+] Служба и HTTP-ответ в норме. Перезагрузка ВМ…", flush=True)
    reboot(vm, ready.stdout.decode().strip())
    if not probe(vm.work):
        print("[-] После перезагрузки служба или HTTP-ответ не соответствуют заданию.\nНет зачёта.")
        return 1
    print("[+] После перезагрузки служба и HTTP-ответ в норме.\nЗачёт.")
    return 0
