"""Provider-specific operations. Only attach disks inside this attempt."""
import ipaddress
import os
import socket
import xml.etree.ElementTree as ET
from pathlib import Path
import re
import shutil
import time

from hosts import PROVIDERS, LabError, cpu_count, hyperv, run, tool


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
        spec = PROVIDERS[self.provider]
        self.cpus = str(cpu_count(spec))
        self.memory = str(spec.get("guest_memory_mib", spec["memory_mib"]))
        self.disk_mib = str(spec.get("guest_disk_mib", spec["disk_mib"]))

    @staticmethod
    def parameters():
        return {}

    def require(self, owned):
        if not owned:
            raise LabError("Принадлежность ВМ не подтверждена. Операция отменена.")


class VMware(Machine):
    @staticmethod
    def probe(provider):
        run("vmrun", "-T", "ws" if provider == "vmware" else "fusion", "list")
        tool("vmware-vdiskmanager")

    def __init__(self, work, state):
        super().__init__(work, state)
        self.vmx = work / "studio.vmx"
        self.target = "ws" if self.provider == "vmware" else "fusion"

    def command(self, *args):
        return run("vmrun", "-T", self.target, *args, timeout=60)

    def create(self, image):
        disk = self.work / "disk.vmdk"
        run("vmware-vdiskmanager", "-r", image, "-t", "0", disk, timeout=240)
        run("vmware-vdiskmanager", "-x", self.disk_mib + "MB", disk, timeout=120)
        settings = {
            ".encoding": "UTF-8", "config.version": "8", "virtualHW.version": "19",
            "displayName": self.name, "guestOS": "ubuntu-64", "numvcpus": self.cpus,
            "memsize": self.memory, "scsi0.present": "TRUE", "scsi0.virtualDev": "lsilogic",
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
            address = private_ip(self.command("getGuestIPAddress", self.vmx))
        except LabError:
            address = None
        if address or os.name != "nt":
            return address
        # Tools can lag behind DHCP. SSH still verifies this attempt's host key.
        try:
            config = self.vmx.read_text(encoding="utf-8")
            mac = re.search(r'(?im)^ethernet0[.]generatedAddress *= *"([0-9a-f:]{17})"', config)
            if mac:
                leases = Path(os.environ["ProgramData"]) / "VMware/vmnetdhcp.leases"
                for block in reversed(leases.read_text(errors="replace").split("lease ")):
                    if f"hardware ethernet {mac[1].lower()};" in block.lower():
                        return private_ip(block.partition("{")[0])
        except OSError:
            pass
        return None

    def destroy(self):
        if self.running():
            self.require(self.vmx.is_file() and self.name in self.vmx.read_text(encoding="utf-8"))
            self.command("stop", self.vmx, "hard")


class VirtualBox(Machine):
    @staticmethod
    def probe(provider):
        version = run("VBoxManage", "--version")
        major = re.search(r"^(\d+)\.", version, re.MULTILINE)
        if not major or int(major[1]) < 7:
            raise LabError("нужен VirtualBox 7 или новее")
        info = run("VBoxManage", "list", "hostinfo")
        if "supports HW virtualization: no" in info:
            raise LabError("нет аппаратной виртуализации")

    def __init__(self, work, state):
        super().__init__(work, state)
        self.state = state
        self.port = state["port"]
        self.attachments = [("0", "hdd", self.work / "disk.vdi"), ("1", "dvddrive", self.iso)]

    @staticmethod
    def parameters():
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            return {"port": sock.getsockname()[1]}

    def cmd(self, *args):
        return run("VBoxManage", *args, timeout=180)

    def create(self, image):
        source = self.work / "source.vmdk"
        disk = self.work / "disk.vdi"
        shutil.copyfile(image, source)
        self.cmd("clonemedium", "disk", source, disk, "--format", "VDI")
        self.cmd("modifymedium", "disk", disk, "--resize", self.disk_mib)
        self.cmd("createvm", "--name", self.name, "--uuid", self.uid, "--ostype", "Ubuntu_64",
                 "--basefolder", self.work, "--register")
        self.cmd("modifyvm", self.uid, "--memory", self.memory, "--cpus", self.cpus, "--ioapic", "on",
                 "--nic1", "nat", "--nic-type1", "virtio", "--natpf1", self.ssh_rule(),
                 "--boot1", "disk", "--boot2", "none", "--boot3", "none", "--boot4", "none")
        self.cmd("storagectl", self.uid, "--name", "IDE", "--add", "ide", "--controller", "PIIX4")
        for port, kind, path in self.attachments:
            self.cmd("storageattach", self.uid, "--storagectl", "IDE", "--port", port,
                     "--device", "0", "--type", kind, "--medium", path)
        self.cmd("modifyvm", self.uid, "--uart1", "0x3f8", "4", "--uart-mode1", "file", self.work / "serial.log")
        self.cmd("startvm", self.uid, "--type", "headless")
        # VirtualBox may report success even when NAT failed to bind at startup.
        # Check the host listener here. SSH still verifies the pinned guest key.
        if not self.forward_ready():
            self.cmd("controlvm", self.uid, "natpf1", "delete", "ssh")
            # The original port may have been taken while the disk was cloned.
            # create() persists this same state when provisioning succeeds.
            self.port = self.parameters()["port"]
            self.state["port"] = self.port
            self.cmd("controlvm", self.uid, "natpf1", self.ssh_rule())
            if not self.forward_ready():
                raise LabError(f"VirtualBox не открыл порт SSH 127.0.0.1:{self.port}.")

    def ssh_rule(self):
        return f"ssh,tcp,127.0.0.1,{self.port},,22"

    def forward_ready(self):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=1):
                    return True
            except OSError:
                time.sleep(0.25)
        return False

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
            fields = dict(re.findall(r'^"?([^"=\n]+)"?="(.*)"$', info, re.MULTILINE))
            self.require(fields.get("CfgFile") == str(expected) and fields.get("name") == self.name)
            # Interrupted creation can leave empty slots. Never power off a VM with foreign media.
            slots = {f"IDE-{port}-0": path for port, _, path in self.attachments}
            for key, value in fields.items():
                if key.startswith("storagecontrollername"):
                    self.require(key == "storagecontrollername0" and value == "IDE")
                if re.fullmatch(r"IDE-[0-9]+-[0-9]+", key) and value not in ("none", "emptydrive"):
                    self.require(key in slots and Path(value) == slots[key])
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
    @staticmethod
    def probe(provider):
        tool("qemu-img")
        tool("virt-install")
        if not os.access("/dev/kvm", os.R_OK | os.W_OK):
            raise LabError("нет доступа к /dev/kvm")
        if "default" not in run("virsh", "-c", "qemu:///system", "net-list", "--name").splitlines():
            raise LabError("нужна активная сеть default с NAT и DHCP")
        network = ET.fromstring(run("virsh", "-c", "qemu:///system", "net-dumpxml", "default"))
        if network.find("forward[@mode='nat']") is None or network.find("ip/dhcp/range") is None:
            raise LabError("сеть default должна использовать NAT и DHCP")

    def virsh(self, *args):
        return run("virsh", "-c", "qemu:///system", *args)

    def create(self, image):
        # The system libvirt account needs traversal, not directory listing.
        self.work.parent.chmod(0o711)
        self.work.chmod(0o711)
        disk = self.work / "disk.qcow2"
        run("qemu-img", "convert", "-f", "qcow2", "-O", "qcow2", image, disk, timeout=240)
        run("qemu-img", "resize", disk, self.disk_mib + "M")
        run("virt-install", "--connect", "qemu:///system", "--name", self.name, "--uuid", self.uid,
            "--virt-type", "kvm", "--memory", self.memory, "--vcpus", self.cpus, "--import", "--noautoconsole",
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
        domain = ET.fromstring(self.virsh("dumpxml", self.uid))
        disks = domain.findall("./devices/disk[@device='disk']/source")
        self.require(self.virsh("domname", self.uid) == self.name
                     and [disk.get("file") for disk in disks] == [str(self.work / "disk.qcow2")])
        if self.running():
            self.virsh("destroy", self.uid)
        self.virsh("undefine", self.uid)


class HyperV(Machine):
    @staticmethod
    def probe(provider):
        hyperv("probe")
        tool("fsutil")
        tool("qemu-img")

    def create(self, image):
        disk = self.work / "disk.vhdx"
        run("qemu-img", "convert", "-f", "qcow2", "-O", "vhdx", image, disk, timeout=240)
        # Hyper-V refuses sparse NTFS files, including VHDX written by qemu-img.
        run("fsutil", "sparse", "setflag", disk, "0", timeout=120)
        hyperv("create", self.name, self.work, self.cpus, self.memory, self.disk_mib)

    def running(self):
        return hyperv("status", self.name, self.work) == "Running"

    def address(self):
        return private_ip(hyperv("address", self.name, self.work))

    def destroy(self):
        hyperv("destroy", self.name, self.work)


class Parallels(Machine):
    @staticmethod
    def probe(provider):
        run("prlctl", "list", "-a")
        tool("prl_convert")
        tool("qemu-img")

    def create(self, image):
        # Convert only the copy. The VM package and all disks stay below work.
        disk = self.work / "disk.vmdk"
        copy = self.work / "source.qcow2"
        run("qemu-img", "convert", "-f", "vmdk", "-O", "qcow2", image, copy, timeout=240)
        run("qemu-img", "resize", copy, self.disk_mib + "M")
        run("qemu-img", "convert", "-O", "vmdk", copy, disk, timeout=240)
        run("prl_convert", disk, f"--dst={self.work}", "--no-reconfig", timeout=240)
        hdds = list(self.work.glob("*.hdd"))
        if len(hdds) != 1:
            raise LabError("Не создан диск Parallels.")
        run("prlctl", "create", self.name, "--distribution", "ubuntu", "--no-hdd", "--home", self.work)
        run("prlctl", "set", self.name, "--cpus", self.cpus, "--memsize", self.memory, "--isolate-vm", "on")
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
