"""Provider-specific operations. Only attach disks inside this attempt."""
import ipaddress
from pathlib import Path
import re
import shutil
import sys
import time

from hosts import LabError, hyperv, run


def private_ip(output):
    for match in re.findall(r"\b(?:\d+\.){3}\d+\b", output):
        ip = ipaddress.ip_address(match)
        if ip.is_private and not (ip.is_loopback or ip.is_unspecified or ip.is_link_local):
            return str(ip)
    return None


class Machine:
    port = 22

    def __init__(self, work, state):
        self.work = work
        self.uid = state["id"]
        self.name = "studio-" + self.uid
        self.provider = state["provider"]
        self.iso = work / "seed.iso"

    def require(self, owned):
        if not owned:
            raise LabError("Принадлежность ВМ не подтверждена. Операция отменена.")


class VMware(Machine):
    def __init__(self, work, state):
        super().__init__(work, state)
        self.vmx = work / "studio.vmx"
        self.target = "ws" if self.provider == "vmware" else "fusion"

    def command(self, *args):
        return run("vmrun", "-T", self.target, *args, timeout=60)

    def create(self, image):
        disk = self.work / "disk.vmdk"
        run("vmware-vdiskmanager", "-r", image, "-t", "0", disk, timeout=240)
        run("vmware-vdiskmanager", "-x", "10GB", disk, timeout=120)
        settings = {
            ".encoding": "UTF-8", "config.version": "8", "virtualHW.version": "19",
            "displayName": self.name, "guestOS": "ubuntu-64", "numvcpus": "2",
            "memsize": "2048", "scsi0.present": "TRUE", "scsi0.virtualDev": "lsilogic",
            "scsi0:0.present": "TRUE", "scsi0:0.fileName": "disk.vmdk",
            "ide1:0.present": "TRUE", "ide1:0.fileName": "seed.iso",
            "ide1:0.deviceType": "cdrom-image", "ethernet0.present": "TRUE",
            "ethernet0.connectionType": "nat", "ethernet0.virtualDev": "e1000",
            "isolation.tools.hgfs.disable": "TRUE", "uuid.action": "create",
        }
        self.vmx.write_text("".join(f'{k} = "{v}"\n' for k, v in settings.items()), encoding="utf-8")
        self.command("start", self.vmx, "nogui")

    def running(self):
        return any(Path(line) == self.vmx for line in self.command("list").splitlines())

    def address(self):
        try:
            return private_ip(self.command("getGuestIPAddress", self.vmx))
        except LabError:
            return None

    def destroy(self):
        if self.running():
            self.require(self.vmx.is_file() and self.name in self.vmx.read_text(encoding="utf-8"))
            self.command("stop", self.vmx, "hard")


class VirtualBox(Machine):
    def __init__(self, work, state):
        super().__init__(work, state)
        self.port = state["port"]

    def cmd(self, *args):
        return run("VBoxManage", *args, timeout=180)

    def create(self, image):
        source = self.work / "source.vmdk"
        disk = self.work / "disk.vdi"
        shutil.copyfile(image, source)
        self.cmd("clonemedium", "disk", source, disk, "--format", "VDI")
        self.cmd("modifymedium", "disk", disk, "--resize", "10240")
        self.cmd("createvm", "--name", self.name, "--uuid", self.uid, "--ostype", "Ubuntu_64",
                 "--basefolder", self.work, "--register")
        self.cmd("modifyvm", self.uid, "--memory", "2048", "--cpus", "2", "--ioapic", "on",
                 "--nic1", "nat", "--natpf1", f"ssh,tcp,127.0.0.1,{self.port},,22",
                 "--boot1", "disk", "--boot2", "none", "--boot3", "none", "--boot4", "none")
        if sys.platform == "win32":
            # Under Windows Hypervisor Platform the emulated KVM clock can stall on boot.
            self.cmd("modifyvm", self.uid, "--paravirt-provider", "none", "--x86-hpet", "on",
                     "--rtc-use-utc", "on")
        self.cmd("storagectl", self.uid, "--name", "SATA", "--add", "sata", "--portcount", "2")
        for port, kind, path in [("0", "hdd", disk), ("1", "dvddrive", self.iso)]:
            self.cmd("storageattach", self.uid, "--storagectl", "SATA", "--port", port,
                     "--device", "0", "--type", kind, "--medium", path)
        self.cmd("startvm", self.uid, "--type", "headless")

    def info(self):
        return self.cmd("showvminfo", self.uid, "--machinereadable")

    def running(self):
        return 'VMState="running"' in self.info()

    def address(self):
        return "127.0.0.1"

    def destroy(self):
        if self.uid in self.cmd("list", "vms"):
            info = self.info().replace("\\\\", "\\")
            expected = self.work / self.name / (self.name + ".vbox")
            self.require(f'CfgFile="{expected}"' in info and f'name="{self.name}"' in info)
            if 'VMState="running"' in info or 'VMState="paused"' in info:
                self.cmd("controlvm", self.uid, "poweroff")
                time.sleep(1)
            self.cmd("unregistervm", self.uid)
        # Release only media from the attempt directory, never delete via the registry.
        for kind, file in [("disk", "disk.vdi"), ("disk", "source.vmdk"), ("dvd", "seed.iso")]:
            path = self.work / file
            if str(path) in self.cmd("list", "hdds" if kind == "disk" else "dvds"):
                self.cmd("closemedium", kind, path)


class KVM(Machine):
    def virsh(self, *args):
        return run("virsh", "-c", "qemu:///system", *args)

    def create(self, image):
        # The system libvirt account needs traversal, not directory listing.
        self.work.parent.chmod(0o711)
        self.work.chmod(0o711)
        disk = self.work / "disk.qcow2"
        run("qemu-img", "convert", "-f", "qcow2", "-O", "qcow2", image, disk, timeout=240)
        run("qemu-img", "resize", disk, "10G")
        run("virt-install", "--connect", "qemu:///system", "--name", self.name, "--uuid", self.uid,
            "--virt-type", "kvm", "--memory", "2048", "--vcpus", "2", "--import", "--noautoconsole",
            "--os-variant", "generic", "--network", "network=default,model=virtio", "--graphics", "none",
            "--disk", f"path={disk},format=qcow2,bus=virtio",
            "--disk", f"path={self.iso},device=cdrom,readonly=on", timeout=120)

    def address(self):
        return private_ip(self.virsh("domifaddr", self.uid, "--source", "lease"))

    def running(self):
        return self.uid in self.virsh("list", "--uuid").splitlines()

    def destroy(self):
        if self.uid not in self.virsh("list", "--all", "--uuid").splitlines():
            return
        disks = self.virsh("domblklist", self.uid)
        self.require(self.virsh("domname", self.uid) == self.name and str(self.work / "disk.qcow2") in disks)
        if self.running():
            self.virsh("destroy", self.uid)
        self.virsh("undefine", self.uid)


class HyperV(Machine):
    def create(self, image):
        disk = self.work / "disk.vhdx"
        run("qemu-img", "convert", "-f", "qcow2", "-O", "vhdx", image, disk, timeout=240)
        hyperv("create", self.name, self.work)

    def running(self):
        return hyperv("status", self.name, self.work) == "Running"

    def address(self):
        return private_ip(hyperv("address", self.name, self.work))

    def destroy(self):
        hyperv("destroy", self.name, self.work)


class Parallels(Machine):
    def create(self, image):
        # Convert only the copy. The VM package and all disks stay below work.
        disk = self.work / "disk.vmdk"
        copy = self.work / "source.qcow2"
        run("qemu-img", "convert", "-f", "vmdk", "-O", "qcow2", image, copy, timeout=240)
        run("qemu-img", "resize", copy, "10G")
        run("qemu-img", "convert", "-O", "vmdk", copy, disk, timeout=240)
        run("prl_convert", disk, f"--dst={self.work}", "--no-reconfig", timeout=240)
        hdds = list(self.work.glob("*.hdd"))
        if len(hdds) != 1:
            raise LabError("Не создан диск Parallels.")
        run("prlctl", "create", self.name, "--distribution", "ubuntu", "--no-hdd", "--home", self.work)
        run("prlctl", "set", self.name, "--cpus", "2", "--memsize", "2048", "--isolate-vm", "on")
        run("prlctl", "set", self.name, "--device-add", "hdd", "--image", hdds[0], "--connect")
        run("prlctl", "set", self.name, "--device-set", "cdrom0", "--image", self.iso, "--connect")
        run("prlctl", "set", self.name, "--device-set", "net0", "--type", "shared")
        run("prlctl", "start", self.name)

    def running(self):
        return "running" in run("prlctl", "status", self.name).lower()

    def address(self):
        return private_ip(run("prlctl", "list", "-f", "-o", "ip", "--no-header", self.name))

    def destroy(self):
        if self.name not in run("prlctl", "list", "-a", "-o", "name", "--no-header").splitlines():
            return
        home = run("prlctl", "list", "-a", "-o", "home", "--no-header", self.name)
        self.require(home.startswith(str(self.work) + "/"))
        if self.running():
            run("prlctl", "stop", self.name, "--kill")
        run("prlctl", "unregister", self.name)


DRIVERS = {
    "vmware": VMware, "fusion": VMware, "virtualbox": VirtualBox,
    "kvm": KVM, "hyperv": HyperV, "parallels": Parallels,
}
