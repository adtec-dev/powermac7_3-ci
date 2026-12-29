#!/usr/bin/env python3
"""openbios.py qemu openbios-ppc pc-bios: look at the device tree of OpenBIOS

And start the second CPU from its prompt, the way an OS does it.
"""
import re
import select
import subprocess
import sys
import time

TIMEOUT = 480      # a QEMU with ASan needs up to 240
I2C = r"/u3@0,f8000000/i2c@f8001000"
COMMANDS = [
    ("show-devs", [r"/u3@0,f8000000/mpic@f8040000",
                   I2C + r"/fan@15e/rpm0@10",
                   I2C + r"/i2c-hwclock@d4/clock@19",
                   I2C + r"/i2c-cpu-voltage@30",
                   I2C + r"/supply-monitor@58/ain1@1",
                   I2C + r"/cpuid@a0",
                   I2C + r"/i2c-cpu-voltage@32",
                   I2C + r"/supply-monitor@5a/ain4@4",
                   I2C + r"/cpuid@a2",
                   I2C + r"/cereal@1c0",
                   r"/cpus/PowerPC,G5@0/l2-cache",
                   r"/cpus/PowerPC,G5@1/l2-cache",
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
    ("dev /u3/i2c/cpuid@a2 .properties", [r"9d a1 f5 f8"]),
    ("dev /cpus/@0 .properties", [r'"PowerPC,G5"', r'"running"',
                                  r"soft-reset\s+71", r"cpuid-phandle",
                                  r"translations"]),
    ("dev /cpus/@1 .properties", [r'"PowerPC,G5"', r'"stopped"',
                                  r"soft-reset\s+72", r"cpuid-phandle",
                                  r"altivec", r"\A(?![\s\S]*translations)"]),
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
        r'cpu0\s+"/cpus/@0"', r'cpu1\s+"/cpus/@1"',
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

# At the reset vector: put PIR + 0x5a00 at 0xc00000, and then keep on
# storing the time base after it
CODE = [0x7C9FFAA6,     # mfspr r4,PIR
        0x3C6000C0,     # lis   r3,0xc0
        0x38845A00,     # addi  r4,r4,0x5a00
        0x90830000,     # stw   r4,0(r3)
        0x7CAC42E6,     # mftb  r5
        0x90A30004,     # stw   r5,4(r3)
        0x4BFFFFF8]     # b     .-8

# There, too: count the resets at 0x1f4 and go on
COUNT = [0x906001F0,    # stw   r3,0x1f0(0)
         0x806001F4,    # lwz   r3,0x1f4(0)
         0x38630001,    # addi  r3,r3,1
         0x906001F4,    # stw   r3,0x1f4(0)
         0x806001F0,    # lwz   r3,0x1f0(0)
         0x4C000024]    # rfid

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


class OpenBIOS:
    def __init__(self, *args):
        qemu, bios, datadir = sys.argv[1:4]
        self.proc = subprocess.Popen(
            [qemu, "-M", "powermac7_3", "-L", datadir, "-bios", bios,
             "-nographic", "-monitor", "none", "-serial", "stdio",
             "-nic", "user,model=sungem", "-prom-env", "auto-boot?=false",
             *args],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT)
        self.ok = True
        start = time.time()
        text = self.until_prompt()
        print("prompt after %.0f s" % (time.time() - start))
        for bad in ("Warning:", "NULL phandle", "no EDID"):
            self.check("no '%s' in the output" % bad, bad not in text)

    def until_prompt(self):
        out, end = b"", time.time() + TIMEOUT
        while time.time() < end and not re.search(rb"\n\d+ > $", out):
            if select.select([self.proc.stdout], [], [], 0.5)[0]:
                data = self.proc.stdout.read1(65536)
                if not data:
                    break
                out += data.replace(b"\r", b"")
        text = out.decode("latin1")
        print(text)
        return text

    def run(self, cmd):
        self.proc.stdin.write(cmd.encode() + b"\r")
        self.proc.stdin.flush()
        return self.until_prompt()

    def value(self, expr):
        """The number an expression leaves"""
        found = re.search(r"<<\s*([0-9a-f]+)\s*>>",
                          self.run('." <" ." <" %s u. ." >" ." >"' % expr))
        return int(found.group(1), 16) if found else None

    def check(self, name, good):
        print("%s %s" % ("ok  " if good else "FAIL", name))
        self.ok &= bool(good)

    def close(self):
        self.proc.kill()
        self.proc.wait()
        return self.ok


def test_tree(ob):
    for cmd, wants in COMMANDS:
        text = ob.run(cmd)
        for want in wants:
            ob.check("%s: %s" % (cmd, want), re.search(want, text, re.I))


def find_macio(ob):
    text = ob.run("dev /ht/pci@3/mac-io .properties")
    found = re.search(r"assigned-addresses\s+82\S+ \S+ (\S+)", text)
    ob.check("mac-io has an address", found)
    return int(found.group(1), 16) if found else 0x80000000


def at_reset(ob, code):
    for i, insn in enumerate(code):
        ob.run("%x %x l!" % (insn, 0x100 + i * 4))


def test_second_cpu(ob, macio):
    ob.run("0 c00000 l! 0 c00004 l!")
    at_reset(ob, CODE)
    ob.check("CPU 1 waits", ob.value("c00000 l@") == 0)
    ob.run("4 %x c! 0 %x c!" % (macio + 0x72, macio + 0x72))
    ob.check("CPU 1 started, PIR 1", ob.value("c00000 l@") == 0x5A01)
    ob.check("its time base runs", time_base_runs(ob))


def time_base_runs(ob):
    ob.run("10 ms")
    first = ob.value("c00004 l@")
    ob.run("10 ms")
    second = ob.value("c00004 l@")
    return None not in (first, second) and first != second


def set_time_bases(ob, val):
    """Register 0x2e of the clock chip"""
    ob.run("f 3 kw! 0 4 kw! 4 0 kw! 0 2 kw! d4 5 kw! 2 1 kw! 10 ms")
    ob.run("2 3 kw! 2e 7 kw! 10 ms 1 3 kw! %x 7 kw! 10 ms" % val)
    ob.run("4 1 kw! 10 ms f 3 kw!")


def test_time_base(ob):
    ob.run(": kw! 10 * f8001003 + c! ;")
    # only that of CPU 1: the firmware needs the other one
    set_time_bases(ob, 0x12)
    ob.check("time base of CPU 1 stops", not time_base_runs(ob))
    set_time_bases(ob, 0x22)
    ob.check("and goes on", time_base_runs(ob))


def test_ipi(ob, macio):
    """The registers of the controller in K2 are little-endian"""
    mpic = macio + 0x40000
    ob.run("40000a00 %x l!" % (mpic + 0x10A0))      # IPI 0: priority 10, 0x40
    ob.run("0 %x l!" % (mpic + 0x21080))            # task priority of CPU 1
    ob.run("2000000 %x l!" % (mpic + 0x20040))      # from CPU 0 to CPU 1
    ob.check("IPI gets to CPU 1",
             ob.value("%x l@" % (mpic + 0x210A0)) == 0x40000000)


def test_first_cpu(ob, macio):
    ob.run("0 1f4 l!")
    at_reset(ob, COUNT)
    ob.run("5 %x c! 4 %x c!" % (macio + 0x71, macio + 0x72))
    ob.check("CPU 0 not reset yet", ob.value("1f4 l@") == 0)
    ob.run("4 %x c! 0 %x c!" % (macio + 0x71, macio + 0x71))
    ob.check("CPU 0 reset once", ob.value("1f4 l@") == 1)


def main():
    ob = OpenBIOS()
    test_tree(ob)
    ob.ok &= check_windows(ob.run)
    ob.ok &= check_radeon(ob.run)
    macio = find_macio(ob)
    test_second_cpu(ob, macio)
    test_time_base(ob)
    test_ipi(ob, macio)
    ok = ob.close()

    ob = OpenBIOS("-smp", "1")
    text = ob.run("show-devs")
    ob.check("-smp 1: CPU 0", "/cpus/PowerPC,G5@0" in text)
    for name in ("/cpus/PowerPC,G5@1", "supply-monitor@5a", "cpuid@a2"):
        ob.check("-smp 1: no " + name, name not in text)
    test_first_cpu(ob, find_macio(ob))
    ok &= ob.close()
    sys.exit(not ok)


main()
