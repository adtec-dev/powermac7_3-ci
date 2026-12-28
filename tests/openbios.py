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
                   r"/usb@b\b", r"/usb@b,1", r"/usb@b,2", r"/firewire@e",
                   r"\A(?![\s\S]*extint-gpio1)"]),
    ("dev /u3/i2c/cpuid .properties", [r"cpuid", r"6f ?a0 ?0f ?09"]),
    ("dev /u3/i2c .properties", [r"keywest-i2c", r"f8001003"]),
    ("dev /u3/mpic .properties", [r"big-endian", r"interrupt-parent"]),
    ("dev /pci@0,f0000000 .properties", [r"AAPL,U3", r"u3-agp",
                                         r"\A(?![\s\S]*available)"]),
    ("dev /pci@0,f0000000/ATY,WhelkParent@10 .properties",
     [r"ATY,RV360", r"pci1002,4152", r"ATY,DDParent", r"8000000"]),
    ("dev /pci@0,f0000000/ATY,WhelkParent@10/ATY,Whelk_A@0 .properties",
     [r"ATY,Whelk\b", r"display", r"linebytes", r"prim", r"EDID",
      r"0+ ?ff ?ff ?ff ?ff ?ff ?ff ?00"]),
    ("dev /pci@0,f0000000/ATY,WhelkParent@10/ATY,Whelk_B@1 .properties",
     [r"secd", r"NONE"]),
    ("dev /ht/pci@3/mac-io .properties", [r"assigned-addresses\s+82"]),
    ("dev /chosen .properties", [r"uni-interrupt-controller", r"pmu +[1-9a-f]",
                                 r"cpu +[1-9a-f]"]),
    ("dev /openprom .properties", [r"OpenFirmware 4"]),
    ("dev /aliases .properties", [
        r'uni-n +"/u3"', r'usb0 +"/ht/pci@3/@8"', r'pci7 +"/ht/pci@7"',
        r'usb-2c +"/ht/pci@4/@b,2"', r'k2-fw +"/ht/pci@5/firewire"',
        r'ki2c +"/ht/pci@3/mac-io/i2c"', r'sata +"/ht/pci@7/k2-sata-root"',
        r'k2-enet +"/ht/pci@6/ethernet"']),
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
    ("dev /u3/dart .properties", [r"u3-dart", r"f8033000\s+00007000"]),
    ("dev /vsp .properties", [r"AAPL,VSP", r"u3-vsp", r"interrupt-parent",
                              r"f9000000\s+01000000",
                              r"\branges\s.*f9 08 00 00 00 00 00 00 "
                              r"f9 08 00 00 00 08 00 00"]),
    ("dev /vsp/veo@f9280000 .properties", [r"f9280000\s+00080000"]),
    ("dev /ht/pci@4/usb@b .properties",
     [r"pci1033,35", r"D3cold", r"interrupts\s+0*1\b", r"#address-cells",
      r"82025810\s+0+\s+80102000\s+0+\s+00001000"]),
    ("dev /ht/pci@4/usb@b,1 .properties",
     [r"pci1033,35", r"D3cold", r"interrupts\s+0*2\b",
      r"82025910\s+0+\s+80101000\s+0+\s+00001000"]),
    ("dev /ht/pci@4/usb@b,2 .properties",
     [r"70 63 69 31 30 33 33 2c 65 30", r"ehci", r"D3cold",
      r"interrupts\s+0*3\b", r"devsel-speed\s+1\b",
      r"82025a10\s+0+\s+80100000\s+0+\s+00000100"]),
    ("dev /ht/pci@5/firewire@e .properties",
     [r"ieee1394", r"pci106b,5811", r"tuned-fifos", r"fast-back-to-back",
      r"interrupts\s.*00 00 00 28 00 00 00 01", r"interrupt-parent",
      r"local-guid\s.*00 0d 93 ff fe 00 00 00",
      r"82037010\s+0+\s+80200000\s+0+\s+00001000"]),
]


# In the order their windows are given out in
BRIDGES = [3, 4, 5, 6, 7, 1, 2]
MEM_BASE = 0x80000000
MB = 1 << 20
# Those of the real machine that do not depend on what else is there
FIXED = {"pci@3/mac-io": 0x80000000, "pci@3/usb@9": 0x80080000,
         "pci@3/usb@8": 0x80081000, "pci@5/ata-6": 0x80204000,
         "pci@6/ethernet": 0x80400000, "pci@7/k2-sata-root": 0x80600000}


def cells(text, name):
    """a property as a list of 32-bit cells, however .properties breaks it"""
    m = re.search(r"(?:^|\s)%s\s+(?:-- \w+ : )?((?:[0-9a-f ]+\n)+)" % name,
                  text)
    digits = re.sub(r"\s", "", m.group(1)) if m else ""
    return [int(digits[i:i + 8], 16) for i in range(0, len(digits), 8)]


def check_windows(run):
    """the windows of the bridges: one after another, and as large as the
    devices found behind them need, with none for a bridge without any"""
    ok = True
    devs = run("show-devs")
    end = MEM_BASE
    for bridge in BRIDGES:
        parent = "/ht@0,f2000000/pci@%d" % bridge
        text = run("dev %s .properties" % parent)
        window = cells(text, "ranges")
        regions = []
        for dev in re.findall(re.escape(parent) + r"/([^/\s]+)\s", devs):
            text = run("dev %s/%s .properties" % (parent, dev))
            prop = cells(text, "assigned-addresses")
            for i in range(0, len(prop), 5):
                regions.append((prop[i + 2], prop[i + 4]))
            name = "pci@%d/%s" % (bridge, dev)
            for fixed, addr in FIXED.items():
                if name.startswith(fixed):
                    good = prop[2:3] == [addr]
                    print("%s %s at 0x%x" % ("ok  " if good else "FAIL",
                                             name, addr))
                    ok &= good
        if regions:
            top = max(base + size for base, size in regions)
            size = (top + MB - 1) // MB * MB - end
            want = [0x82000000, 0, end, 0x82000000, 0, end, 0, size]
            good = window == want and min(regions)[0] >= end
            end += size
        else:
            good = not window
        print("%s window of pci@%d: %s for %s" % (
            "ok  " if good else "FAIL", bridge,
            " ".join("%x" % c for c in window) or "none",
            " ".join("%x+%x" % r for r in sorted(regions)) or "nothing"))
        ok &= good
    return ok


def check_radeon(run):
    """memory, registers and ROM where the real machine has them"""
    text = run("dev /pci@0,f0000000/ATY,WhelkParent@10 .properties")
    prop = cells(text, "assigned-addresses")
    got = {prop[i] & 0xFF: (prop[i + 2], prop[i + 4])
           for i in range(0, len(prop) - 4, 5)}
    ok = got == {0x10: (0xB0000000, 0x10000000), 0x18: (0xA0000000, 0x10000),
                 0x30: (0xA0020000, 0x20000)}
    print("%s regions of the Radeon: %s" % ("ok  " if ok else "FAIL",
          " ".join("%x: %x+%x" % (r, *got[r]) for r in sorted(got))))
    return ok


def main():
    qemu, bios, datadir = sys.argv[1:4]
    p = subprocess.Popen(
        [qemu, "-M", "powermac7_3", "-L", datadir, "-bios", bios,
         "-nographic", "-monitor", "none", "-serial", "stdio",
         "-nic", "user,model=sungem", "-prom-env", "auto-boot?=false"],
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

    def run(cmd):
        p.stdin.write(cmd.encode() + b"\r")
        p.stdin.flush()
        return until_prompt()

    ok = True
    start = time.time()
    text = until_prompt()
    print(text)
    print("prompt after %.0f s" % (time.time() - start))
    for bad in ("Warning: no calibration", "NULL phandle", "no EDID"):
        if bad in text:
            print("FAIL '%s' in the output" % bad)
            ok = False
    for cmd, wants in COMMANDS:
        text = run(cmd)
        print(text)
        for want in wants:
            found = re.search(want, text, re.I) is not None
            print("%s %s: %s" % ("ok  " if found else "FAIL", cmd, want))
            ok &= found
    ok &= check_windows(run)
    ok &= check_radeon(run)
    p.kill()
    sys.exit(not ok)


main()
