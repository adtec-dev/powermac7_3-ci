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
                   r"/ht@0,f2000000",
                   r"/mac-io@7/gpio@50/pmu-interrupt@9",
                   r"/mac-io@7/gpio@50/programmer-switch@11",
                   r"/mac-io@7/gpio@50/fcu-hw-reset@3a",
                   r"/mac-io@7/i2c@18000/deq@6a",
                   r"/mac-io@7/timer@15000",
                   r"/mac-io@7/fans@4c/fan@3",
                   r"/mac-io@7/escc-legacy@12000/ch-a@12004",
                   r"\A(?![\s\S]*extint-gpio1)"]),
    ("dev /u3/i2c/cpuid .properties", [r"cpuid", r"6f ?a0 ?0f ?09"]),
    ("dev /u3/i2c .properties", [r"keywest-i2c", r"f8001003"]),
    ("dev /u3/mpic .properties", [r"big-endian", r"interrupt-parent"]),
    ("dev /pci@0,f0000000 .properties", [r"AAPL,U3", r"u3-agp",
                                         r"\A(?![\s\S]*available)"]),
    ("dev /ht/pci@3/mac-io .properties", [r"assigned-addresses\s+82"]),
    ("dev /chosen .properties", [r"uni-interrupt-controller", r"pmu +[1-9a-f]",
                                 r"cpu +[1-9a-f]"]),
    ("dev /openprom .properties", [r"OpenFirmware 4"]),
    ("dev /aliases .properties", [
        r'uni-n +"/u3"', r'usb0 +"/ht/pci@3/@8"', r'pci7 +"/ht/pci@7"',
        r'ki2c +"/ht/pci@3/mac-io/i2c"', r'sata +"/ht/pci@7/k2-sata-root"',
        # -nic none: there is no Ethernet
        r"\A(?![\s\S]*k2-enet)"]),
    ("dev /ht/pci@3/mac-io .properties", [
        r"#interrupt-cells +2", r"ranges.*82 01 38 10", r"devsel-speed +1",
        r"\A(?![\s\S]*(subsystem|interrupt-parent|cache-line))"]),
    ("dev /ht/pci@3/mac-io/gpio/headphone-detect .properties", [
        r'"headphone-detect", "gpio15", "gpio"', r"3d 00 00 00 00",
        r"interrupt-parent", r"built-in"]),
    ("dev /ht/pci@3/mac-io/gpio/pmu-interrupt .properties", [
        r'"pmu-interrupt", "gpio01"\}', r"2f 00 00 00 01"]),
    ("dev /ht/pci@3/mac-io/i2c/deq .properties", [r"i2c-address +6a"]),
    ("dev /ht/pci@3/mac-io/fans/fan .properties", [r"PWR SUPPLY"]),
    ("dev /ht/pci@3/mac-io/escc/ch-a .properties", [
        r"16 00 00 00 01 00 00 00 05 00 00 00 00 00 00 00 06",
        r"\A(?![\s\S]*slot-names)"]),
    ("dev /ht/pci@3/mac-io/via-pmu .properties", [r"pmu-version +d07f0c",
                                                  r"interrupt-parent"]),
    ("dev /ht/pci@3/mac-io/via-pmu/power-mgt .properties", [
        r"max-aux-power", r"\A(?![\s\S]*prim-info)"]),
    ("dev /ht/pci@5/ata-6 .properties", [r"40-conductor", r"lba-48"]),
    ("dev /ht/pci@7/k2-sata-root/k2-sata@1 .properties", [r"B \(lower\)"]),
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
            print("FAIL '%s' in the output" % bad)
            ok = False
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
