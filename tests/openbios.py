#!/usr/bin/env python3
"""openbios.py qemu openbios-ppc pc-bios: look at the device tree of OpenBIOS"""
import re
import select
import subprocess
import sys
import time

TIMEOUT = 240      # a QEMU with ASan is slow
COMMANDS = [
    ("show-devs", [r"/u3@0,f8000000/mpic@f8040000",
                   r"/u3@0,f8000000/i2c@f8001000/fan@15e/rpm0@10",
                   r"/u3@0,f8000000/i2c@f8001000/cpuid@a0",
                   r"/u3@0,f8000000/i2c@f8001000/supply-monitor@58/ain1@1",
                   r"/ht@0,f2000000"]),
    ("dev /u3/i2c/cpuid .properties", [r"cpuid", r"6f ?a0 ?0f ?09"]),
    ("dev /u3/i2c .properties", [r"keywest-i2c", r"f8001003"]),
    ("dev /u3/mpic .properties", [r"big-endian", r"interrupt-parent"]),
    ("dev /pci@0,f0000000 .properties", [r"AAPL,U3", r"u3-agp",
                                         r"\A(?![\s\S]*available)"]),
    ("dev /ht/pci@3/mac-io .properties", [r"assigned-addresses\s+82"]),
    ("dev /chosen .properties", [r"uni-interrupt-controller"]),
]


def main():
    qemu, bios, datadir = sys.argv[1:4]
    p = subprocess.Popen(
        [qemu, "-M", "powermac7_3", "-L", datadir, "-bios", bios,
         "-nographic", "-monitor", "none", "-serial", "stdio", "-nic", "none",
         "-prom-env", "auto-boot?=false"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT)

    def until_prompt():
        out, end = b"", time.time() + TIMEOUT
        while time.time() < end and not re.search(rb"\n\d+ > $", out):
            if select.select([p.stdout], [], [], 0.5)[0]:
                data = p.stdout.read1(65536)
                if not data:
                    break
                out += data.replace(b"\r", b"")
        return out.decode("latin1")

    ok = True
    start = time.time()
    text = until_prompt()
    print(text)
    print("prompt after %.0f s" % (time.time() - start))
    for bad in ("Warning: no calibration", "NULL phandle"):
        if bad in text:
            print("note: '%s' in the output" % bad)
            ok &= bad == "NULL phandle"     # known, from before this
    for cmd, wants in COMMANDS:
        p.stdin.write(cmd.encode() + b"\r")
        p.stdin.flush()
        text = until_prompt()
        print(text)
        for want in wants:
            found = re.search(want, text, re.I) is not None
            print("%s %s: %s" % ("ok  " if found else "FAIL", cmd, want))
            ok &= found
    p.kill()
    sys.exit(not ok)


main()
