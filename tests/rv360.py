#!/usr/bin/env python3
"""rv360.py qemu-system-ppc64: drive the Radeon of powermac7_3 over qtest

Sets a mode, looks at the screen, uses the 2D engine the way NetBSD's radeonfb
does, reads the EDID, and then gives the engine coordinates, offsets and
pitches that lead out of the video memory.
"""
import json
import os
import random
import socket
import struct
import subprocess
import sys
import tempfile
import time

CFG_ADDR, CFG_DATA = 0xF0800000, 0xF0C00000
# where the firmware of the real machine puts them
REGS, ROM, FB = 0xA0000000, 0xA0020000, 0xB0000000
VRAM = 128 << 20
# what radeonfb puts in MC_FB_LOCATION: the bus address of the aperture
MC = FB

GMC_FILL32 = 0x50F006D0 | 2 << 24 | 3 << 12
GMC_COPY32 = 0x50CC06F0 | 2 << 24 | 3 << 12
GMC_MONO32 = 0x50CC06F0 | 3 << 24 | 0 << 12 | 1 << 3
GMC_HOST32 = 0x50CC06F0 | 3 << 24 | 3 << 12


class Card:
    def __init__(self, qemu, *args):
        self.dir = tempfile.TemporaryDirectory()
        path = os.path.join(self.dir.name, "q")
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(path)
        srv.listen(1)
        srv.settimeout(60)
        mon = socket.socket(socket.AF_UNIX)
        mon.bind(path + "mp")
        mon.listen(1)
        mon.settimeout(60)
        bios = os.path.join(self.dir.name, "bios")
        with open(bios, "wb") as f:
            f.write(bytes(4096))
        self.proc = subprocess.Popen(
            [qemu, "-M", "powermac7_3", "-accel", "qtest", "-display", "none",
             "-qtest", "unix:" + path, "-qtest-log", "/dev/null",
             "-qmp", "unix:" + path + "mp", "-bios", bios, "-nic", "none", *args])
        # QEMU opens the one and then the other, in no order we can count on
        self.mon = mon.accept()[0].makefile("rw")
        self.file = srv.accept()[0].makefile("rw")
        assert "QMP" in json.loads(self.mon.readline())
        self.qmp("qmp_capabilities")

    def qmp(self, cmd, **args):
        self.mon.write(json.dumps({"execute": cmd, "arguments": args}) + "\n")
        self.mon.flush()
        while True:
            line = self.mon.readline()
            if not line:
                sys.exit("QEMU went away at: " + cmd)
            reply = json.loads(line)
            if "event" not in reply:
                assert "return" in reply, reply
                return reply["return"]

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

    # these keep the order of the bytes, whatever the guest is
    def put(self, addr, data):
        self.cmd("write 0x%x 0x%x 0x%s" % (addr, len(data), data.hex()))

    def get(self, addr, n):
        return bytes.fromhex(self.cmd("read 0x%x 0x%x" % (addr, n))[1][2:])

    # the host bridge takes the low bits from the address of the access
    def cfg(self, reg, val=None):
        data = CFG_DATA + (reg & 7)
        self.put(CFG_ADDR, struct.pack("<I", 1 << 16 | reg))
        if val is None:
            return struct.unpack("<I", self.get(data, 4))[0]
        self.put(data, struct.pack("<I", val))

    def plug(self, on):
        """the cable of the monitor"""
        parent = "/machine/unattached"
        path, = [parent + "/" + prop["name"]
                 for prop in self.qmp("qom-list", path=parent)
                 if prop["type"] == "child<ati-rv360>"]
        self.qmp("qom-set", path=path, property="monitor", value=on)

    def rd(self, reg):
        return struct.unpack("<I", self.get(REGS + reg, 4))[0]

    def wr(self, reg, val):
        self.put(REGS + reg, struct.pack("<I", val & 0xFFFFFFFF))

    def pll(self, index, val=None):
        self.wr(0x08, index | (0 if val is None else 0x80))
        if val is None:
            return self.rd(0x0C)
        self.wr(0x0C, val)

    def pixels(self, offset, n):
        return list(struct.unpack("<%dI" % n, self.get(FB + offset, n * 4)))

    def screen(self):
        path = os.path.join(self.dir.name, "s.ppm")
        self.qmp("screendump", filename=path)
        with open(path, "rb") as f:
            assert f.readline() == b"P6\n"
            w, h = map(int, f.readline().split())
            assert f.readline() == b"255\n"
            data = f.read()
        return w, h, lambda x, y: tuple(data[(y * w + x) * 3:][:3])

    def close(self):
        self.proc.kill()
        self.proc.wait()


good = True


def check(name, got, want):
    global good
    ok = got == want
    good &= ok
    if isinstance(got, int) and not isinstance(got, bool):
        got, want = hex(got), hex(want)
    print("%-4s %-38s %s%s" % ("ok" if ok else "FAIL", name, got,
                               "" if ok else ", not %s" % (want,)))


def config_space(c):
    check("IDs", c.cfg(0), 0x41521002)
    check("class and revision", c.cfg(8), 0x03000000)
    check("subsystem", c.cfg(0x2C), 0x41521002)
    check("min grant, INTA", c.cfg(0x3C) & 0xFFFFFF00, 0x00080100)
    for name, reg, want in (("frame buffer BAR", 0x10, 0xF0000008),
                            ("no BAR 1", 0x14, 0),
                            ("register BAR", 0x18, 0xFFFF0000),
                            ("ROM BAR", 0x30, 0xFFFE0001)):
        c.cfg(reg, 0xFFFFFFFF)
        check(name, c.cfg(reg), want)
    c.cfg(0x10, FB)
    c.cfg(0x18, REGS)
    c.cfg(0x30, ROM | 1)
    c.cfg(0x04, 2)
    check("nothing in the ROM", c.get(ROM, 4), b"\xff" * 4)


def registers(c):
    check("memory size", c.rd(0xF8), VRAM)
    check("aperture size", c.rd(0x108), VRAM)
    check("aperture base", c.rd(0x100), FB)
    check("IDs in the registers", c.rd(0xF00), 0x41521002)
    check("idle, room in the FIFO", c.rd(0xE40), 64)

    c.wr(0x10, 0x55555555)
    check("BIOS_0_SCRATCH", c.rd(0x10), 0x55555555)
    c.put(REGS + 0x11, b"\xaa")
    check("a byte of it", c.rd(0x10), 0x5555AA55)
    check("the same byte", c.get(REGS + 0x11, 1), b"\xaa")
    c.wr(0, 0x10)
    check("through MM_DATA", c.rd(4), 0x5555AA55)
    for index in (0, 4, 0x10000, 0x7FFFFFFC):
        c.wr(0, index)
        c.wr(4, 0x12345678)
        check("MM_INDEX 0x%x" % index, c.rd(4), 0)
    c.wr(0, 0x80000100)
    c.wr(4, 0x11223344)
    check("memory through MM_DATA", c.get(FB + 0x100, 4), b"\x44\x33\x22\x11")
    c.wr(0, 0x80000000 | VRAM)
    c.wr(4, 1)
    check("beyond it", c.rd(4), 0)

    c.pll(3, 0x800C)
    check("PLL update is done", c.pll(3), 0x0C)
    c.wr(0x08, 3)
    c.wr(0x0C, 0x99)
    check("PLL without the write bit", c.pll(3), 0x0C)


def set_mode(c, crtc, width, height, fmt, stride, offset):
    n = {2: 1, 3: 2, 4: 2, 6: 4}[fmt]
    block = crtc * 0x100
    c.wr(0x148, (MC + VRAM - 1) & 0xFFFF0000 | MC >> 16)
    c.wr(0x23C + block, MC)
    c.wr(0x200 + block, (width // 8 - 1) << 16 | width // 8 + 19)
    c.wr(0x208 + block, (height - 1) << 16 | height + 39)
    c.wr(0x224 + block, offset)
    c.wr(0x22C + block, stride // n // 8)
    if crtc:
        c.wr(0x3F8, 0x02000000 | fmt << 8)
    else:
        c.wr(0x54, 0x8048)
        c.wr(0x50, 0x03000000 | fmt << 8)


def screen(c):
    set_mode(c, 0, 640, 480, 6, 2560, 0)
    c.put(FB, struct.pack("<3I", 0xFF0000, 0x00FF00, 0x0000FF))
    w, h, at = c.screen()
    check("32 bit mode", (w, h), (640, 480))
    check("red, green, blue", [at(x, 0) for x in range(4)],
          [(255, 0, 0), (0, 255, 0), (0, 0, 255), (0, 0, 0)])
    c.put(FB + 479 * 2560 + 639 * 4, b"\xff\xff\xff\x00")
    check("the last pixel", c.screen()[2](639, 479), (255, 255, 255))

    c.wr(0x224, 2560 * 479)
    check("CRTC_OFFSET", c.screen()[2](639, 0), (255, 255, 255))

    set_mode(c, 0, 800, 600, 2, 832, 0x100000)
    c.wr(0x7C, 0)
    c.wr(0xB0, 5)
    c.wr(0xB8, 0x12 << 22 | 0x34 << 12 | 0x56 << 2)
    c.wr(0xB4, 0x789ABC)
    c.put(FB + 0x100000 + 832, b"\x05\x06")
    w, h, at = c.screen()
    check("8 bit mode", (w, h), (800, 600))
    check("palette", [at(0, 1), at(1, 1)],
          [(0x12, 0x34, 0x56), (0x78, 0x9A, 0xBC)])
    c.wr(0xB0, 5 << 16)
    check("palette, read back", c.rd(0xB8),
          0x12 << 22 | 0x34 << 12 | 0x56 << 2)
    # back to what the rest of this test takes for granted
    c.wr(0xB0, 5)
    c.wr(0xB4, 0x050505)
    c.wr(0xB4, 0x060606)

    set_mode(c, 0, 640, 480, 4, 1280, 0)
    c.put(FB, struct.pack("<2H", 0xF800, 0x001F))
    at = c.screen()[2]
    check("16 bit mode", [at(0, 0), at(1, 0)], [(248, 0, 0), (0, 0, 248)])

    c.wr(0x54, 0x8448)
    check("CRTC_DISPLAY_DIS", c.screen()[2](0, 0), (0, 0, 0))
    set_mode(c, 1, 1024, 768, 6, 4096, 0x200000)
    c.put(FB + 0x200000, b"\x01\x02\x03\x00")
    w, h, at = c.screen()
    check("the second CRTC", (w, h, at(0, 0)), (1024, 768, (3, 2, 1)))
    c.wr(0x3F8, 0)

    # An offset and a pitch that lead out of the memory show black
    set_mode(c, 0, 2048, 2048, 6, 8192, VRAM - 8192 * 4)
    c.put(FB + VRAM - 4, b"\xff\xff\xff\x00")
    at = c.screen()[2]
    check("the end of the memory", [at(2047, 3), at(2047, 4)],
          [(255, 255, 255), (0, 0, 0)])
    c.wr(0x23C, 0)
    check("a base below the memory", c.screen()[2](2047, 3), (0, 0, 0))


def vblank(c):
    set_mode(c, 0, 640, 480, 6, 2560, 0)
    c.wr(0x5C, 2)
    check("no vertical blank yet", c.rd(0x5C) & 2, 0)
    c.cmd("clock_step 17000000")
    check("one frame later", c.rd(0x5C) & 2, 2)
    lines = set()
    for _ in range(40):
        c.cmd("clock_step 900000")
        lines.add(c.rd(0x210) >> 16)
    check("the current line moves", len(lines) > 20 and max(lines) < 520, True)
    check("no interrupt", c.cfg(4) >> 19 & 1, 0)
    c.wr(0x40, 4)
    c.cmd("clock_step 17000000")
    check("interrupt of the vertical blank", (c.rd(0x44) & 4,
                                              c.cfg(4) >> 19 & 1), (4, 1))
    c.wr(0x40, 0)
    c.wr(0x44, 4)
    check("acknowledged", (c.rd(0x44) & 4, c.cfg(4) >> 19 & 1), (0, 0))


def swapping(c):
    c.wr(0xB00, 1 << 8 | 2 << 20)
    c.put(FB + 0x1000, b"\x00\x11\x22\x33")
    check("32 bit swap, a word", c.get(FB + VRAM + 0x1000, 4),
          b"\x33\x22\x11\x00")
    check("read the same way", c.get(FB + 0x1000, 4), b"\x00\x11\x22\x33")
    check("a byte", c.get(FB + 0x1001, 1), b"\x11")
    check("a half", c.get(FB + 0x1002, 2), b"\x22\x33")
    c.put(FB + VRAM - 4, b"\x01\x02\x03\x04")
    c.wr(0xB00, 1 << 8 | 1 << 20)
    check("16 bit swap", c.get(FB + 0x1000, 4), b"\x22\x33\x00\x11")
    c.wr(0xB00, 1 << 8)
    check("the last word", c.get(FB + VRAM - 4, 4), b"\x04\x03\x02\x01")
    # a surface of its own
    c.wr(0xB04, 0x1000)
    c.wr(0xB08, 0x1FFF)
    c.wr(0xB0C, 2 << 20)
    c.wr(0xB00, 0)
    c.put(FB + 0x1FFC, b"\x01\x02\x03\x04\x05\x06\x07\x08")
    c.wr(0xB0C, 0)
    check("only inside of the surface", c.get(FB + 0x1FFC, 8),
          b"\x04\x03\x02\x01\x05\x06\x07\x08")
    c.wr(0xB00, 1 << 8)


def ddc(c):
    reg, sda, scl = 0x64, 1, 1

    def lines(d, k):
        nonlocal sda, scl
        sda, scl = d, k
        c.wr(reg, (0 if d else 1 << 16) | (0 if k else 1 << 17))
        return c.rd(reg) >> 8 & 3

    def send(byte):
        for i in range(8):
            bit = byte >> (7 - i) & 1
            lines(bit, 0)
            lines(bit, 1)
            lines(bit, 0)
        lines(1, 0)
        ack = not lines(1, 1) & 1
        lines(1, 0)
        return ack

    def receive(more):
        val = 0
        for _ in range(8):
            lines(1, 0)
            val = val << 1 | lines(1, 1) & 1
            lines(1, 0)
        lines(not more, 0)
        lines(not more, 1)
        lines(not more, 0)
        return val

    def start():
        lines(1, 0)
        lines(1, 1)
        lines(0, 1)
        lines(0, 0)

    check("DDC lines are high", lines(1, 1), 3)
    start()
    acks = [send(0xA0), send(0)]
    start()
    acks.append(send(0xA1))
    check("the monitor answers", acks, [True] * 3)
    edid = bytes(receive(i < 127) for i in range(128))
    lines(0, 0)
    lines(0, 1)
    lines(1, 1)
    check("EDID header", edid[:8], b"\x00\xff\xff\xff\xff\xff\xff\x00")
    check("EDID checksum", sum(edid) & 0xFF, 0)
    dtd = edid[54:72]
    check("preferred mode", (dtd[2] | dtd[4] >> 4 << 8,
                             dtd[5] | dtd[7] >> 4 << 8), (1680, 1050))
    reg = 0x60
    start()
    check("nobody on the VGA connector", send(0xA0), False)
    lines(1, 1)


FP_GEN, FP2_GEN, INT_CNTL, INT_STATUS = 0x284, 0x288, 0x40, 0x44
SENSE, POL, FP_INT, FP2_INT = 1 << 8, 1 << 9, 1 << 4, 1 << 10


def hpd_map(c):
    c.cfg(0x18, REGS)
    c.cfg(4, 6)


def hpd_state(c):
    """sense line, status, and the interrupt at the PCI slot"""
    status = c.rd(INT_STATUS)
    assert not status & FP2_INT and not c.rd(FP2_GEN) & SENSE
    return (int(bool(c.rd(FP_GEN) & SENSE)), int(bool(status & FP_INT)),
            c.cfg(4) >> 19 & 1)


def hpd_answer(c):
    """what the drivers do: wait for the other level, and acknowledge"""
    cntl = c.rd(FP_GEN)
    c.wr(FP_GEN, cntl & ~POL if cntl & SENSE else cntl | POL)
    c.wr(INT_STATUS, FP_INT)


def hpd_begin(c, enable):
    c.cmd("clock_step 1000000")
    c.wr(INT_CNTL, enable)
    hpd_answer(c)
    check("at rest", hpd_state(c), (1, 0, 0))


def pull(c, reg):
    c.wr(reg, 1 << 17)
    c.wr(reg, 0)


def hpd_plugging(c):
    hpd_begin(c, FP_INT)
    c.wr(FP_GEN, c.rd(FP_GEN) & ~SENSE)
    check("the sense line is read-only", hpd_state(c), (1, 0, 0))
    c.plug(False)
    check("monitor out", hpd_state(c), (0, 1, 1))
    hpd_answer(c)
    check("acknowledged", hpd_state(c), (0, 0, 0))
    pull(c, 0x64)
    c.cmd("clock_step 1000000")
    check("DDC without a monitor", hpd_state(c), (0, 0, 0))
    c.plug(True)
    check("monitor in", hpd_state(c), (1, 1, 1))
    hpd_answer(c)
    check("acknowledged again", hpd_state(c), (1, 0, 0))
    c.wr(INT_CNTL, 0)


def hpd_quirk(c):
    hpd_begin(c, 0)
    pull(c, 0x64)
    check("not enabled, no interrupt", hpd_state(c), (0, 1, 0))
    c.wr(INT_CNTL, FP_INT)
    check("still pending when enabled", hpd_state(c), (0, 1, 1))

    hpd_begin(c, FP_INT)
    c.wr(0x64, 1 << 17)
    check("DDC pulls the sense line", hpd_state(c), (0, 1, 1))
    hpd_answer(c)
    check("acknowledged", hpd_state(c), (0, 0, 0))
    for _ in range(20):
        c.cmd("clock_step 100000")
        pull(c, 0x64)
    check("low for all of the transfer", hpd_state(c), (0, 0, 0))
    c.cmd("clock_step 400000")
    check("and a little longer", hpd_state(c), (0, 0, 0))
    c.cmd("clock_step 200000")
    check("another one when it is over", hpd_state(c), (1, 1, 1))
    hpd_answer(c)

    c.wr(0x64, 1 << 17)
    c.plug(False)
    hpd_answer(c)
    c.wr(0x64, 0)
    c.cmd("clock_step 1000000")
    check("monitor out during a transfer", hpd_state(c), (0, 0, 0))
    c.plug(True)
    hpd_begin(c, FP_INT)
    pull(c, 0x60)
    c.cmd("clock_step 1000000")
    check("the lines of the other connector", hpd_state(c), (1, 0, 0))

    c.wr(0x64, 1 << 17)
    c.qmp("system_reset")
    while c.cfg(0x18):
        time.sleep(0.1)
    c.cmd("clock_step 1000000")
    hpd_map(c)
    check("after a reset", hpd_state(c), (1, 0, 0))


def hpd_no_quirk(c):
    hpd_begin(c, FP_INT)
    pull(c, 0x64)
    check("DDC leaves the sense line", hpd_state(c), (1, 0, 0))
    c.cmd("clock_step 1000000")
    check("and later", hpd_state(c), (1, 0, 0))


def engine_init(c, stride=2560):
    pitch = stride // 64 << 22 | MC >> 10
    c.wr(0x16E0, pitch)
    c.wr(0x16E8, 0x1FFF1FFF)
    c.wr(0x16CC, 0xFFFFFFFF)
    c.wr(0x16C0, 3)


def fill(c, x, y, w, h, color):
    c.wr(0x146C, GMC_FILL32)
    c.wr(0x147C, color)
    c.wr(0x16C0, 3)
    c.wr(0x1438, y << 16 | x)
    c.wr(0x1598, w << 16 | h)


def copy(c, sx, sy, dx, dy, w, h):
    # as radeonfb_bitblt(): from the end if the source is before the target
    d = 0
    if sy < dy or (sy == dy and sx < dx):
        sy, dy = sy + h - 1, dy + h - 1
        sx, dx = sx + w - 1, dx + w - 1
    else:
        d = 3
    c.wr(0x146C, GMC_COPY32)
    c.wr(0x16C0, d)
    c.wr(0x1434, sy << 16 | sx)
    c.wr(0x1438, dy << 16 | dx)
    c.wr(0x1598, w << 16 | h)


def engine(c):
    set_mode(c, 0, 640, 480, 6, 2560, 0)
    engine_init(c)
    fill(c, 0, 0, 640, 480, 0)
    fill(c, 10, 20, 3, 2, 0x112233)
    want = [0, 0x112233, 0x112233, 0x112233, 0]
    check("fill", [c.pixels((y * 640 + 9) * 4, 5) for y in (19, 20, 21, 22)],
          [[0] * 5, want, want, [0] * 5])
    check("on the screen", c.screen()[2](12, 21), (0x11, 0x22, 0x33))

    c.put(FB, struct.pack("<8I", *range(1, 9)))
    copy(c, 0, 0, 2, 0, 6, 1)
    check("copy to the right, overlapping", c.pixels(0, 8),
          [1, 2, 1, 2, 3, 4, 5, 6])
    copy(c, 2, 0, 0, 0, 6, 1)
    check("copy to the left", c.pixels(0, 8), [1, 2, 3, 4, 5, 6, 5, 6])
    for y in range(4):
        fill(c, 100, 100 + y, 1, 1, y + 1)
    copy(c, 100, 100, 100, 101, 1, 3)
    check("copy down, overlapping",
          [c.pixels((y * 640 + 100) * 4, 1)[0] for y in range(100, 104)],
          [1, 1, 2, 3])

    c.wr(0x146C, GMC_FILL32 & ~(1 << 30))
    c.wr(0x16CC, 0x00FF00FF)
    c.wr(0x147C, 0xFFFFFFFF)
    c.wr(0x1438, 0)
    c.wr(0x1598, 1 << 16 | 1)
    check("write mask", c.pixels(0, 1), [0x00FF00FF])
    c.wr(0x146C, GMC_FILL32 & ~0xFF0000 | 0x5A0000)
    c.wr(0x147C, 0x0F0F0F0F)
    c.wr(0x1598, 1 << 16 | 1)
    check("exclusive or", c.pixels(0, 1), [0x0FF00FF0])

    # radeonfb_putchar(): an 8 pixels wide font at the right of 32 bits
    fill(c, 0, 0, 64, 4, 9)
    c.wr(0x146C, GMC_MONO32)
    c.wr(0x1640, 8)
    c.wr(0x1644, 16)
    c.wr(0x15D8, 1)
    c.wr(0x15DC, 0)
    c.wr(0x1590, 0)
    c.wr(0x1594, (8 - 24 & 0xFFFF) << 16 | 0)
    c.wr(0x1598, 32 << 16 | 2)
    c.put(REGS + 0x17C0, b"\0\0\0\xa1")
    c.put(REGS + 0x17C0, b"\0\0\0\x0f")
    check("a character", [c.pixels(y * 2560 + 28, 10) for y in (0, 1, 2)],
          [[9, 1, 0, 1, 0, 0, 0, 0, 1, 9], [9, 0, 0, 0, 0, 1, 1, 1, 1, 9],
           [9] * 10])

    c.wr(0x146C, GMC_HOST32)
    c.wr(0x1594, 1 << 16 | 0)
    c.wr(0x1598, 2 << 16 | 2)
    for i in range(5):
        c.wr(0x17C0, 0x100 + i)
    check("colours from the host",
          [c.pixels(y * 2560, 4) for y in (0, 1, 2)],
          [[9, 0x100, 0x101, 9], [9, 0x102, 0x103, 9], [9] * 4])

    c.wr(0x146C, GMC_HOST32 & ~0xF00 | 2 << 8)
    c.wr(0x1594, 0)
    c.wr(0x1598, 6 << 16 | 1)
    c.wr(0x17C0, 0x04030201)
    c.wr(0x17C0, 0x08070605)
    check("8 bits each", c.get(FB, 8), b"\1\2\3\4\5\6\0\0")
    c.wr(0x172C, 2)
    c.wr(0x1598, 4 << 16 | 1)
    c.wr(0x17C0, 0x04030201)
    c.wr(0x172C, 0)
    check("swapped by RBBM_GUICNTL", c.get(FB, 4), b"\4\3\2\1")


def cursor(c):
    c.wr(0x260, 0x80000000 | 0x300000)
    c.put(FB + 0x300000, (b"\0" * 8 + b"\xff" * 8) * 64)
    c.wr(0x26C, 0)
    c.wr(0x270, 0xFFFFFF)
    c.wr(0x268, 0x80000000 | 5 << 16 | 3)
    c.wr(0x264, 100 << 16 | 50)
    check("cursor is not locked", c.rd(0x260) >> 31, 0)
    c.wr(0x50, c.rd(0x50) | 1 << 16)
    c.screen()
    c.wr(0x260, 0x07FFFFF0)
    c.screen()
    c.wr(0x260, 0)
    c.wr(0x268, 0x3F003F)
    c.screen()
    c.wr(0x50, c.rd(0x50) & ~(1 << 16))
    c.screen()


def bounds(c):
    """Nothing of this may do more than leave the memory as it is"""
    engine_init(c)
    c.put(FB, b"\x5a" * 64)
    c.put(FB + VRAM - 64, b"\x5a" * 64)
    for name, pitch in (("the address before the memory", (MC >> 10) - 1),
                        ("the address after it", (MC + VRAM) >> 10),
                        ("address 0", 0),
                        ("the highest one", 0x3FFFFF)):
        for stride in (0, 1, 40, 255):
            c.wr(0x16E0, stride << 22 | pitch)
            fill(c, 0, 0, 200, 1, 0)
            copy(c, 0, 0, 0, 0, 200, 1)
        check(name, (c.get(FB, 64), c.get(FB + VRAM - 64, 64)),
              (b"\x5a" * 64,) * 2)

    c.wr(0x16E0, 40 << 22 | (MC + VRAM - 2560 * 4) >> 10)
    fill(c, 0, 0, 640, 8191, 0x77)
    check("a fill over the end", c.pixels(VRAM - 8, 2), [0x77] * 2)
    check("does not wrap", c.get(FB, 64), b"\x5a" * 64)

    engine_init(c)
    c.wr(0x16C0, 0)
    c.wr(0x146C, GMC_FILL32)
    c.wr(0x1438, 0)
    c.wr(0x1598, 100 << 16 | 100)
    check("a fill to the upper left", c.pixels(0, 2), [0x77, 0x5A5A5A5A])

    rnd = random.Random(360)
    odd = [0, 1, 0x1FFF, 0x2000, 0x3FFF, 0x7FFF, 0x8000, 0xFFFF]
    pair = lambda: rnd.choice(odd) << 16 | rnd.choice(odd)
    for _ in range(3000):
        small = rnd.randrange(65) << 16 | rnd.randrange(65)
        c.wr(rnd.choice((0x1428, 0x142C, 0x16E0)), rnd.getrandbits(30))
        c.wr(0x146C, rnd.choice((GMC_FILL32, GMC_COPY32, GMC_MONO32,
                                 GMC_HOST32)) & ~0xF00 |
             rnd.choice((2, 3, 4, 6, 15)) << 8 | rnd.getrandbits(4) |
             (rnd.getrandbits(8) << 16 if rnd.random() < 0.2 else 0))
        c.wr(0x16C0, rnd.getrandbits(2))
        for reg in (0x1434, 0x1438, 0x16EC, 0x16F0):
            c.wr(reg, pair())
        c.wr(rnd.choice((0x1598, 0x143C, 0x1588)),
             pair() if rnd.random() < 0.02 else small)
        for _ in range(rnd.randrange(4)):
            c.wr(rnd.randrange(0x17C0, 0x17E4, 4), rnd.getrandbits(32))
        # the registers change under a blit that waits for data
        if rnd.random() < 0.3:
            c.wr(0x140C, rnd.choice(odd))
            c.wr(0x17C0, rnd.getrandbits(32))
    check("random blits", c.rd(0xE40), 64)

    for _ in range(300):
        for reg in (0x50, 0x3F8, 0x148, 0x200, 0x208, 0x224, 0x22C, 0x23C,
                    0x260, 0x264, 0x268, 0x300, 0x308, 0x324, 0x32C, 0x33C):
            c.wr(reg, rnd.getrandbits(32))
        c.wr(0x50, c.rd(0x50) & ~(1 << 26) | 3 << 24)
        c.wr(0x54, 0)
        # a mode with that many pixels takes the test too long
        c.wr(0x200, rnd.randrange(32) << 16)
        c.wr(0x300, rnd.randrange(32) << 16)
        c.screen()
    for reg in range(0, 0x10000, 4):
        c.wr(reg, rnd.getrandbits(32))
        c.rd(reg)
    check("random modes and registers", c.rd(0xF00), 0x41521002)

    c.cmd("clock_step 100000000")
    c.qmp("system_reset")
    c.cmd("clock_step 1000")
    check("the BAR after a reset", c.cfg(0x10), 8)


def main():
    c = Card(sys.argv[1])
    for part in (config_space, registers, screen, vblank, swapping, ddc,
                 engine, cursor, bounds):
        print("== " + part.__name__)
        part(c)
    c.close()
    for args, parts in (
            ((), (hpd_plugging, hpd_quirk)),
            (("-global", "ati-rv360.ddc-disturbs-hpd=off"),
             (hpd_no_quirk, hpd_plugging, ddc))):
        c = Card(sys.argv[1], *args)
        hpd_map(c)
        for part in parts:
            print("== " + " ".join((part.__name__,) + args))
            part(c)
        c.close()
    sys.exit(not good)


main()
