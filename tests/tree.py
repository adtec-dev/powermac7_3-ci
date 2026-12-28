#!/usr/bin/env python3
"""tree.py qemu openbios-ppc pc-bios [machine]: print the device tree"""
import re
import select
import subprocess
import sys
import time

TIMEOUT = 60


class OpenBIOS:
    def __init__(self, qemu, bios, datadir, machine="powermac7_3"):
        self.proc = subprocess.Popen(
            [qemu, "-M", machine, "-L", datadir, "-bios", bios,
             "-nographic", "-monitor", "none", "-serial", "stdio",
             "-prom-env", "auto-boot?=false"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT)
        self.until_prompt()

    def until_prompt(self):
        out, end = b"", time.time() + TIMEOUT
        while time.time() < end and not re.search(rb"\n\d+ > $", out):
            if select.select([self.proc.stdout], [], [], 0.5)[0]:
                data = self.proc.stdout.read1(65536)
                if not data:
                    break
                out += data.replace(b"\r", b"")
        return out.decode("latin1")

    def cmd(self, line):
        self.proc.stdin.write(line.encode() + b"\r")
        self.proc.stdin.flush()
        return self.until_prompt()

    def devices(self):
        return re.findall(r"^[0-9a-f]{8} (/\S*)", self.cmd("show-devs"), re.M)


def main():
    ob = OpenBIOS(*sys.argv[1:5])
    for dev in ob.devices():
        print("==", dev)
        text = ob.cmd("dev %s .properties" % dev)
        print("\n".join(text.split("\n")[1:-2]))
    ob.proc.kill()


if __name__ == "__main__":
    main()
