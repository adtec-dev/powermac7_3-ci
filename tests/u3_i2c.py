#!/usr/bin/env python3
"""u3_i2c.py qemu-system-ppc64: drive the I2C controller of U3 over qtest

The two transfer functions follow the order of register accesses of the Linux
and the NetBSD driver, which differ in when they change AAK.
"""
import os
import socket
import subprocess
import sys
import tempfile

BASE = 0xF8001003
MODE, CONTROL, STATUS, ISR, IER, ADDR, SUBADDR, DATA = range(8)
AAK, XADDR, STOP = 1, 2, 4
I_DATA, I_ADDR, I_STOP = 1, 2, 4
MPIC_SRC0 = 0xF8040000 + 0x10000


class QTest:
    def __init__(self, qemu, base=BASE, args=("-nic", "none")):
        self.base = base
        self.dir = tempfile.TemporaryDirectory()
        path = os.path.join(self.dir.name, "q")
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(path)
        srv.listen(1)
        srv.settimeout(30)
        # there has to be something to load, though nothing runs it
        bios = os.path.join(self.dir.name, "bios")
        with open(bios, "wb") as f:
            f.write(bytes(4096))
        self.proc = subprocess.Popen(
            [qemu, "-M", "powermac7_3", "-accel", "qtest", "-display", "none",
             "-qtest", "unix:" + path, "-qtest-log", "/dev/null",
             "-bios", bios, *args])
        self.file = srv.accept()[0].makefile("rw")

    def cmd(self, line):
        self.file.write(line + "\n")
        self.file.flush()
        while True:
            reply = self.file.readline().split()
            if not reply:
                sys.exit("QEMU went away at: " + line)
            if reply[0] != "IRQ":
                assert reply[0] == "OK", (line, reply)
                return reply

    def rd(self, reg):
        return int(self.cmd("readb 0x%x" % (self.base + reg * 16))[1], 0)

    def wr(self, reg, val):
        self.cmd("writeb 0x%x 0x%x" % (self.base + reg * 16, val))

    def wait(self, bit):
        for _ in range(100):
            if self.rd(ISR) & bit:
                return
            self.cmd("clock_step 10000")
        sys.exit("no interrupt 0x%x" % bit)

    def close(self):
        self.proc.kill()
        self.proc.wait()


def start(q, chan, addr):
    q.wr(ISR, q.rd(ISR))
    q.wr(MODE, chan << 4 | 4)
    q.wr(STATUS, 0)
    q.wr(ADDR, addr)
    q.wr(CONTROL, XADDR)
    q.wait(I_ADDR)
    return bool(q.rd(STATUS) & 2)


def finish(q):
    q.wait(I_STOP)
    q.wr(ISR, 0xF)
    assert not q.rd(STATUS) & 1, "still busy"


def write(q, chan, addr, data):
    ack = start(q, chan, addr)
    irq = I_ADDR
    for byte in data if ack else []:
        q.wr(DATA, byte)
        q.wr(ISR, irq)
        irq = I_DATA
        q.wait(I_DATA)
        assert q.rd(STATUS) & 2, "data not acknowledged"
    if ack:
        q.wr(CONTROL, STOP)
    q.wr(ISR, irq)
    finish(q)
    return ack


def read_linux(q, chan, addr, n):
    assert start(q, chan, addr | 1), "no answer from 0x%x" % addr
    out = []
    if n > 1:
        q.wr(CONTROL, AAK)
    q.wr(ISR, I_ADDR)
    while n:
        q.wait(I_DATA)
        out.append(q.rd(DATA))
        n -= 1
        q.wr(ISR, I_DATA)
        if n == 1:
            q.wr(CONTROL, 0)
        q.wr(ISR, I_DATA)
    finish(q)
    return out


def read_netbsd(q, chan, addr, n):
    assert start(q, chan, addr | 1), "no answer from 0x%x" % addr
    out = []
    if n > 1:
        q.wr(CONTROL, q.rd(CONTROL) | AAK)
    q.wr(ISR, I_ADDR)
    while n:
        q.wait(I_DATA)
        out.append(q.rd(DATA))
        n -= 1
        if n == 0:
            q.wr(CONTROL, 0)
        q.wr(ISR, I_DATA)
    finish(q)
    return out


# name, bus, address, bytes to write first, what has to come back
READS = [
    ("DS1775 temperature 30", 0, 0x94, [0], [30, 0]),
    ("MAX6690 local 40", 0, 0x98, [0], [40]),
    ("MAX6690 remote 50", 0, 0x98, [1], [50]),
    ("MAX6690 device id", 0, 0x98, [0xFE], [0x4D]),
    ("DS1631 before a conversion", 0, 0x96, [0xAA], [0xC4, 0]),
    ("DS1631 configuration", 0, 0x96, [0xAC], [0x8C]),
    ("AD7417 temperature 35", 0, 0x58, [0], [35, 0]),
    ("AD7417 TOTI", 0, 0x58, [3], [0x50, 0]),
    ("cpuid", 0, 0xA0, [0, 0], [0x6F, 0xA0, 0x0F, 0x09]),
    ("cpuid fan limits", 0, 0xA0, [0, 0x4C], [1, 0x2C, 0x0C, 0x80]),
    ("AD7417 of CPU B", 0, 0x5A, [0], [35, 0]),
    ("cpuid of CPU B", 0, 0xA2, [0, 0x44], [0x9D, 0xA1, 0xF5, 0xF8]),
    ("PCA9556 output", 0, 0x30, [1], [0]),
    ("PCA9556 polarity", 0, 0x30, [2], [0xF0]),
    ("PCA9556 configuration", 0, 0x32, [3], [0xFF]),
    ("clock at the high frequency", 0, 0xD4, [0x19], [5]),
    ("clock time bases running", 0, 0xD4, [0x2E], [0x22]),
    ("cereal", 1, 0xC0, [0], [0]),
    ("FCU RPM fans", 1, 0x5E, [0x0D], [0x7F]),
    ("FCU PWM fans", 1, 0x5E, [0x2D], [0x06]),
]


def check(name, got, want):
    print("%-4s %-34s %s" % ("ok" if got == want else "FAIL", name, got))
    return got == want


def main():
    q = QTest(sys.argv[1])
    ok = True
    for read in (read_linux, read_netbsd):
        for name, chan, addr, ptr, want in READS:
            assert write(q, chan, addr, ptr), "no answer: " + name
            got = read(q, chan, addr, len(want))
            ok &= check(read.__name__[5:] + " " + name, got, want)

    write(q, 0, 0x96, [0x51])
    write(q, 0, 0x96, [0xAA])
    ok &= check("DS1631 25 after one", read_linux(q, 0, 0x96, 2), [25, 0])

    for chan, raw in ((1, 529), (2, 410), (3, 512), (4, 328)):
        write(q, 0, 0x58, [1, chan << 5])
        write(q, 0, 0x58, [4])
        hi, lo = read_netbsd(q, 0, 0x58, 2)
        ok &= check("AD7417 channel %d" % chan, (hi << 8 | lo) >> 6, raw)

    write(q, 1, 0x5E, [0x16, 1500 >> 5, 1500 << 3 & 0xFF])
    write(q, 1, 0x5E, [0x17])
    hi, lo = read_netbsd(q, 1, 0x5E, 2)
    ok &= check("FCU fan 3 at 1500 rpm", (hi << 8 | lo) >> 3, 1500)

    for reg, val in ((1, 0x51), (2, 0), (3, 0)):
        write(q, 0, 0x32, [reg, val])
    write(q, 0, 0x32, [0])
    ok &= check("PCA9556 pins as driven", read_linux(q, 0, 0x32, 1), [0x51])
    write(q, 0, 0x30, [3])
    ok &= check("PCA9556 of CPU A as it was", read_linux(q, 0, 0x30, 1),
                [0xFF])

    write(q, 0, 0xD4, [0xC1])
    write(q, 0, 0xD4, [0x19])
    ok &= check("clock at the low frequency", read_linux(q, 0, 0xD4, 1), [1])
    write(q, 0, 0xD4, [0x2E, 0x11])
    write(q, 0, 0xD4, [0x2E])
    ok &= check("clock time bases stopped", read_linux(q, 0, 0xD4, 1), [0x11])

    ok &= check("nobody at 0x20", write(q, 0, 0x20, [0]), False)
    ok &= check("FCU not on the first bus", write(q, 0, 0x5E, [0]), False)
    ok &= check("DS1775 after a NAK", read_linux(q, 0, 0x94, 2), [30, 0])

    # The interrupt reaches source 0 of the controller in U3
    q.cmd("writel 0x%x 0x%x" % (MPIC_SRC0, 0x00480010))
    q.wr(IER, 0xF)
    start(q, 0, 0x94)
    active = int(q.cmd("readl 0x%x" % MPIC_SRC0)[1], 0) >> 30 & 1
    ok &= check("interrupt at the U3 MPIC", active, 1)
    q.close()

    q = QTest(sys.argv[1], args=("-nic", "none", "-smp", "1"))
    for addr in (0x32, 0x5A, 0xA2):
        ok &= check("-smp 1: nobody at 0x%x" % addr, write(q, 0, addr, [0]),
                    False)
    ok &= check("-smp 1: CPU A is there", write(q, 0, 0x58, [0]), True)
    q.close()
    sys.exit(not ok)


if __name__ == "__main__":
    main()
