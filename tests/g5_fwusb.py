#!/usr/bin/env python3
"""g5_fwusb.py qemu-system-ppc64: the FireWire controller and the USB functions
of powermac7_3 over qtest

The register offsets, the bits and the descriptors are those of the 1394 Open
Host Controller Interface Specification 1.1, and for USB those of the user's
manual of the uPD720101 (S16336EJ4V0UM).
"""
import os
import random
import socket
import struct
import subprocess
import sys
import tempfile

HT_CONFIG = 0xF2000000
CYCLE = 125000                  # ns
RESET = 200000                  # ns, longer than a bus reset
UNMAPPED = 0x7FF00000           # neither memory nor PCI

ok = True


def check(name, got, want):
    global ok
    good = got == want
    ok &= good
    if isinstance(got, int) and not isinstance(got, bool):
        got, want = hex(got), hex(want)
    print("%-4s %-46s %s%s" % ("ok" if good else "FAIL", name, got,
                               "" if good else ", not %s" % want))


class QTest:
    def __init__(self, qemu, *args):
        self.dma = 0            # where in memory address 0 of the devices is
        self.dir = tempfile.TemporaryDirectory()
        path = os.path.join(self.dir.name, "q")
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(path)
        srv.listen(1)
        srv.settimeout(30)
        bios = os.path.join(self.dir.name, "bios")
        with open(bios, "wb") as f:
            f.write(bytes(4096))
        self.proc = subprocess.Popen(
            [qemu, "-M", "powermac7_3", "-accel", "qtest", "-display", "none",
             "-qtest", "unix:" + path, "-qtest-log", "/dev/null",
             "-bios", bios, "-nic", "none", *args])
        conn = srv.accept()[0]
        conn.settimeout(120)    # an endless loop in the device ends here
        self.file = conn.makefile("rw")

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

    # The registers are little endian and the CPU is not
    def readl(self, addr):
        val = int(self.cmd("readl 0x%x" % addr)[1], 0)
        return struct.unpack("<I", struct.pack(">I", val))[0]

    def writel(self, addr, val):
        val = struct.unpack("<I", struct.pack(">I", val & 0xFFFFFFFF))[0]
        self.cmd("writel 0x%x 0x%x" % (addr, val))

    def read(self, addr, size):
        return bytes.fromhex(self.cmd("read 0x%x %d" %
                                      (addr + self.dma, size))[1][2:])

    def write(self, addr, data):
        self.cmd("write 0x%x %d 0x%s" % (addr + self.dma, len(data),
                                         data.hex()))

    def quads(self, addr, num):
        return list(struct.unpack("<%dI" % num, self.read(addr, num * 4)))

    def write_quads(self, addr, *quads):
        self.write(addr, struct.pack("<%dI" % len(quads), *quads))

    def step(self, ns):
        self.cmd("clock_step %d" % ns)

    def close(self):
        self.proc.kill()
        self.proc.wait()


class PCIFunc:
    """A function behind one of the bridges, which it sets up as well"""
    def __init__(self, q, bridge, slot, func=0):
        self.q = q
        window = 0x80000000 + bridge * 0x100000
        cfg = HT_CONFIG | bridge << 11
        q.writel(cfg | 0x18, bridge << 16 | bridge << 8)
        q.writel(cfg | 0x20, window >> 16 | window)
        q.writel(cfg | 0x04, 6)
        self.cfg = (HT_CONFIG | 1 << 24 | bridge << 16 | slot << 11 |
                    func << 8)
        self.bar = window + func * 0x1000

    def conf(self, reg):
        return self.q.readl(self.cfg | reg)

    def enable(self):
        self.q.writel(self.cfg | 0x10, self.bar)
        self.q.writel(self.cfg | 0x04, 6)
        return self

    def r(self, reg):
        return self.q.readl(self.bar + reg)

    def w(self, reg, val):
        self.q.writel(self.bar + reg, val)

    def bar_size(self):
        self.q.writel(self.cfg | 0x10, 0xFFFFFFFF)
        size = -(self.conf(0x10) & ~0xF) & 0xFFFFFFFF
        self.q.writel(self.cfg | 0x10, self.bar)
        return size

    def irq(self):
        return bool(self.conf(0x04) >> 16 & 8)


# Registers
(CSR_DATA, CSR_COMPARE, CSR_CONTROL, BUS_OPTIONS, GUID_HI, GUID_LO,
 ROM_MAP, PW_LO, PW_HI, HCC_SET, HCC_CLEAR, SELF_ID_BUF, SELF_ID_COUNT) = (
    0x0C, 0x10, 0x14, 0x20, 0x24, 0x28, 0x34, 0x38, 0x3C, 0x50, 0x54, 0x64,
    0x68)
(INT_SET, INT_CLEAR, MASK_SET, IT_CLEAR, IR_CLEAR, LINK_SET, LINK_CLEAR,
 NODE_ID, PHY_CTL, TIMER, ASYNC_FILTER, PHYS_FILTER, PHYS_BOUND) = (
    0x80, 0x84, 0x88, 0x94, 0xA4, 0xE0, 0xE4, 0xE8, 0xEC, 0xF0, 0x100, 0x110,
    0x120)
ATRQ, ATRS, ARRQ, ARRS = 0x180, 0x1A0, 0x1C0, 0x1E0
IT0, IR0 = 0x200, 0x400
# Bits
LPS, POSTED, LINK_ENABLE, SOFT_RESET = 1 << 19, 1 << 18, 1 << 17, 1 << 16
MASTER, TIMER_ENABLE, RCV_PHY, RCV_SELF_ID = 1 << 21, 1 << 20, 1 << 10, 1 << 9
RUN, WAKE, DEAD, ACTIVE = 1 << 15, 1 << 12, 1 << 11, 1 << 10
I_REQ_TX, I_RQPKT, I_RSPKT = 1, 1 << 4, 1 << 5
I_ISOCH_TX, I_ISOCH_RX, I_POSTED_ERR = 1 << 6, 1 << 7, 1 << 8
I_SELF_ID2, I_SELF_ID, I_BUS_RESET = 1 << 15, 1 << 16, 1 << 17
I_ACCESS_FAIL, I_CYCLE_SYNCH, I_CYCLE_LOST = 1 << 18, 1 << 20, 1 << 22
I_UNRECOVERABLE = 1 << 24
# Event codes
MISSING_ACK, DESCRIPTOR_READ, DATA_READ, BUS_RESET = 3, 6, 7, 9
TCODE_ERR, UNKNOWN, COMPLETE, PENDING, BUSY, TYPE_ERROR = (
    0x0B, 0x0E, 0x11, 0x12, 0x14, 0x1E)
ALWAYS = 3 << 20 | 3 << 18      # interrupt, and the branch control


class Fw(PCIFunc):
    """A controller with its own memory for descriptors and buffers"""
    def __init__(self, q, bridge, slot, mem):
        super().__init__(q, bridge, slot)
        self.mem = mem
        self.enable()

    def phy_read(self, reg):
        self.w(PHY_CTL, 1 << 15 | reg << 8)
        val = self.r(PHY_CTL)
        assert val >> 31 and val >> 24 & 0xF == reg, hex(val)
        return val >> 16 & 0xFF

    def phy_write(self, reg, val):
        self.w(PHY_CTL, 1 << 14 | reg << 8 | val)

    def start(self):
        self.w(HCC_SET, SOFT_RESET)
        self.w(HCC_SET, LPS)
        self.q.step(RESET)
        self.phy_write(4, 0xC4)         # link, contender, power class 4
        self.w(SELF_ID_BUF, self.mem)
        self.w(LINK_SET, RCV_SELF_ID)
        self.w(INT_CLEAR, 0xFFFFFFFF)
        self.w(HCC_SET, LINK_ENABLE)

    def bus_reset(self, reg1=0x3F):
        self.phy_write(1, 0x40 | reg1)
        self.q.step(RESET)

    def self_ids(self):
        num = self.r(SELF_ID_COUNT) >> 2 & 0x1FF
        quads = self.q.quads(self.mem, num)
        assert all(a ^ b == 0xFFFFFFFF
                   for a, b in zip(quads[1::2], quads[2::2])), quads
        return quads[1::2]

    def node(self):
        return self.r(NODE_ID) & 0x3F

    def run(self, ctx, ptr, flags=0):
        self.w(ctx + 4, 0xFFFFFFFF)
        self.w(ctx + 0xC, ptr)
        self.w(ctx, RUN | flags)
        self.q.step(1000)

    def stop(self, ctx):
        self.w(ctx + 4, RUN)

    def send(self, header, data=None, addr=None):
        """Send one packet, and return the event code"""
        q, desc = self.q, self.mem + 0x1000
        block = data is not None
        q.write_quads(desc, (0 if block else 1 << 28 | ALWAYS) | 2 << 24 |
                      len(header) * 4, 0, 0, 0,
                      *(header + [0] * (4 - len(header))))
        last = desc
        if block:
            last = desc + 0x20
            if addr is None:
                addr = self.mem + 0x2000
                q.write(addr, data)
            q.write_quads(last, 1 << 28 | ALWAYS | len(data), addr, 0, 0)
        self.w(INT_CLEAR, I_REQ_TX)
        self.run(ATRQ, desc | (3 if block else 2))
        self.stop(ATRQ)
        return q.quads(last + 0xC, 1)[0] >> 16 & 0x1F

    def request(self, to, tcode, offset, extra=None, data=None):
        header = [2 << 16 | 0x15 << 10 | 1 << 8 | tcode << 4,
                  (0xFFC0 | to) << 16 | offset >> 32, offset & 0xFFFFFFFF]
        if extra is not None:
            header.append(extra)
        return self.send(header, data)

    def receive(self, ctx, size=0x800):
        """Give an AR context an empty buffer"""
        n = (ctx - ARRQ) // 0x20
        desc, buf = self.mem + 0x3000 + n * 0x100, self.mem + 0x4000 + n * 0x800
        self.q.write(buf, bytes(0x800))
        self.q.write_quads(desc, 2 << 28 | ALWAYS | 1 << 27 | size, buf, 0,
                           size)
        self.run(ctx, desc | 1)
        return buf


def test_usb(qemu):
    print("== USB")
    q = QTest(qemu, "-device", "usb-mouse,usb_version=1,bus=usb-bus.2,port=2",
              "-device", "usb-mouse,usb_version=1,bus=usb-bus.2,port=5")
    for slot in 8, 9:
        f = PCIFunc(q, 3, slot)
        check("K2 USB at %d: ID" % slot, f.conf(0), 0x0040106B)
        check("K2 USB at %d: class" % slot, f.conf(8), 0x0C031001)
        check("K2 USB at %d: pin and timing" % slot, f.conf(0x3C) & ~0xFF,
              0x56030100)
        check("K2 USB at %d: no subsystem" % slot, f.conf(0x2C), 0)
        check("K2 USB at %d: revision" % slot,
              PCIFunc.enable(f).r(0) & 0xFF, 0x10)
        check("K2 USB at %d: size" % slot, f.bar_size(), 0x1000)
    funcs = [PCIFunc(q, 4, 11, i).enable() for i in range(3)]
    check("uPD720101: sizes", [f.bar_size() for f in funcs],
          [0x1000, 0x1000, 0x100])
    want = [(0x00351033, 0x0C031043, 0x2A010100),
            (0x00351033, 0x0C031043, 0x2A010200),
            (0x00E01033, 0x0C032004, 0x22100300)]
    for i, f in enumerate(funcs):
        check("uPD720101 function %d: ID" % i, f.conf(0), want[i][0])
        check("uPD720101 function %d: subsystem" % i, f.conf(0x2C), want[i][0])
        check("uPD720101 function %d: class" % i, f.conf(8), want[i][1])
        check("uPD720101 function %d: pin and timing" % i,
              f.conf(0x3C) & ~0xFF, want[i][2])
    first, second, ehci = funcs
    check("ports of the first OHCI", first.r(0x48) & 0xFF, 3)
    check("ports of the second OHCI", second.r(0x48) & 0xFF, 2)
    check("EXT1", ehci.conf(0xE0), 0x6C903305)
    check("USBLEGSUP", ehci.conf(0xE8), 1)
    check("EHCI version and CAPLENGTH", ehci.r(0), 0x01000020)
    check("HCSPARAMS", ehci.r(4), 0x2385)
    check("HCCPARAMS", ehci.r(8), 0xE880)
    check("HCSP-PORTROUTE", ehci.r(0xC), 0x1010)
    # Port 2 of the chip is the first of the 2nd OHCI, and 5 the 3rd of the 1st
    check("the first OHCI has a device at its third port",
          [first.r(0x54 + i * 4) & 1 for i in range(3)], [0, 0, 1])
    check("the second OHCI has a device at its first port",
          [second.r(0x54 + i * 4) & 1 for i in range(2)], [1, 0])
    ehci.w(0x20 + 0x40, 1)
    check("CONFIGFLAG takes the ports from the OHCIs",
          [f.r(r) & 1 for f, r in ((first, 0x5C), (second, 0x54))], [0, 0])
    q.close()


def test_registers(qemu):
    print("== FireWire, an empty bus")
    q = QTest(qemu)
    a = Fw(q, 5, 14, 0x100000)
    check("ID", a.conf(0), 0x0042106B)
    check("class", a.conf(8), 0x0C001000)
    check("size", a.bar_size(), 0x1000)
    check("subsystem", a.conf(0x2C), 0x5811106B)
    check("pin and timing", a.conf(0x3C) & ~0xFF, 0x180C0100)
    check("fast back-to-back, medium", a.conf(4) >> 16, 0x0280)
    check("Version", a.r(0), 0x00010010)
    check("GUID", a.r(GUID_HI) << 32 | a.r(GUID_LO), 0x000D93FFFE000000)
    a.w(GUID_LO, 1)
    check("GUID is read-only", a.r(GUID_LO), 0xFE000000)
    check("BusOptions", a.r(BUS_OPTIONS), 0xB003)
    a.w(PHY_CTL, 1 << 15 | 2 << 8)
    check("no PHY access without LPS", a.r(INT_SET) & I_ACCESS_FAIL,
          I_ACCESS_FAIL)

    a.start()
    check("PHY: three ports", a.phy_read(2), 0xE3)
    check("PHY: root", a.phy_read(0), 0x03)
    a.w(MASK_SET, 1 << 31 | I_BUS_RESET)
    check("no interrupt", a.irq(), False)
    a.phy_write(1, 0x7F)
    check("busReset", a.r(INT_SET) & I_BUS_RESET, I_BUS_RESET)
    check("interrupt", a.irq(), True)
    a.w(INT_CLEAR, I_BUS_RESET)
    check("busReset stays during the reset", a.r(INT_SET) & I_BUS_RESET,
          I_BUS_RESET)
    q.step(RESET)
    check("selfIDComplete", a.r(INT_SET) & (I_SELF_ID | I_SELF_ID2),
          I_SELF_ID | I_SELF_ID2)
    a.w(INT_CLEAR, I_BUS_RESET)
    check("interrupt is gone", a.irq(), False)
    check("generation in the buffer", q.quads(0x100000, 1)[0] >> 16,
          a.r(SELF_ID_COUNT) >> 16)
    check("self-IDs", a.self_ids(), [0x807FCC56])
    check("NodeID", a.r(NODE_ID), 0xC800FFC0)
    gen = a.r(SELF_ID_COUNT) >> 16
    a.bus_reset()
    check("next generation", a.r(SELF_ID_COUNT) >> 16, gen + 1 & 0xFF)
    a.w(INT_CLEAR, 0xFFFFFFFF)

    a.w(CSR_COMPARE, 0x3F)
    a.w(CSR_DATA, 0)
    a.w(CSR_CONTROL, 0)
    check("BUS_MANAGER_ID was free", [a.r(CSR_CONTROL) >> 31, a.r(CSR_DATA)],
          [1, 0x3F])

    # A node does not hear itself
    check("request to the own node", a.request(0, 4, 0x1000), MISSING_ACK)
    check("reqTxComplete", a.r(INT_SET) & I_REQ_TX, I_REQ_TX)
    check("request to nobody", a.request(5, 4, 0x1000), MISSING_ACK)
    check("bad tcode", a.send([0xF << 4, 0, 0]), TCODE_ERR)
    header = [2 << 16 | 1 << 4, 0xFFC50000, 0x1000, 8 << 16]
    check("data from unmapped memory", a.send(header, bytes(8), UNMAPPED),
          DATA_READ)
    check("data from the own registers", a.send(header, bytes(8), a.bar),
          DATA_READ)

    for name, ptr, event in (
            ("descriptor in unmapped memory", UNMAPPED | 2, DESCRIPTOR_READ),
            ("descriptor in the own registers", a.bar | 2, DESCRIPTOR_READ),
            ("Z of 0", 0x101000, UNKNOWN), ("Z of 15", 0x10100F, UNKNOWN)):
        a.w(INT_CLEAR, 0xFFFFFFFF)
        a.run(ATRQ, ptr)
        check(name, a.r(ATRQ) & (DEAD | ACTIVE | 0x1F), DEAD | event)
        check("unrecoverableError", a.r(INT_SET) & I_UNRECOVERABLE,
              I_UNRECOVERABLE)
        a.stop(ATRQ)
        check("not dead any more", a.r(ATRQ) & DEAD, 0)

    # A program that goes round in circles
    q.write_quads(0x101000, 1 << 28 | 2 << 24 | ALWAYS | 12, 0, 0x101002, 0,
                  2 << 16 | 4 << 4, 0xFFC50000, 0, 0)
    a.run(ATRQ, 0x101002)
    q.step(20 * CYCLE)
    check("endless program", a.r(ATRQ) & (ACTIVE | DEAD), ACTIVE)
    a.stop(ATRQ)
    q.step(20 * CYCLE)
    check("stopped", a.r(ATRQ) & (RUN | ACTIVE), 0)

    # What was added to the end of a program goes out after a wake
    q.write_quads(0x101000, 1 << 28 | 2 << 24 | ALWAYS | 12, 0, 0, 0,
                  2 << 16 | 4 << 4, 0xFFC50000, 0, 0)
    q.write_quads(0x101100, 1 << 28 | 2 << 24 | ALWAYS | 12, 0, 0, 0,
                  2 << 16 | 4 << 4, 0xFFC50000, 0, 0)
    a.run(ATRQ, 0x101002)
    q.write_quads(0x101008, 0x101102)
    a.w(ATRQ, WAKE)
    q.step(1000)
    check("wake", q.quads(0x10110C, 1)[0] >> 16 & 0x1F, MISSING_ACK)
    a.stop(ATRQ)

    a.w(SELF_ID_BUF, UNMAPPED)
    a.bus_reset()
    check("self-IDs to unmapped memory", a.r(SELF_ID_COUNT) >> 31, 1)

    # Time
    a.w(LINK_SET, TIMER_ENABLE)
    a.w(TIMER, 5 << 25 | 7990 << 12)
    q.step(20 * CYCLE)
    check("cycle timer goes on to the next second", a.r(TIMER) >> 12,
          6 << 13 | 10)
    a.w(INT_CLEAR, 0xFFFFFFFF)
    q.step(2 * CYCLE)
    check("cycleLost without a master",
          a.r(INT_SET) & (I_CYCLE_LOST | I_CYCLE_SYNCH),
          I_CYCLE_LOST | I_CYCLE_SYNCH)
    a.w(LINK_SET, MASTER)
    a.w(INT_CLEAR, 0xFFFFFFFF)
    q.step(2 * CYCLE)
    check("none with one", a.r(INT_SET) & I_CYCLE_LOST, 0)
    a.w(HCC_SET, SOFT_RESET)
    check("soft reset", [a.r(HCC_SET) & (LPS | LINK_ENABLE), a.r(INT_SET),
                         a.r(MASK_SET)], [0, 0, 0])
    q.close()


def test_display(qemu):
    print("== FireWire, the hub of a display")
    q = QTest(qemu, "-device", "firewire-repeater,peer=/machine/firewire,"
              "port=0,peer-port=2")
    a = Fw(q, 5, 14, 0x100000)
    a.start()
    a.bus_reset()
    check("self-IDs", a.self_ids(), [0x803F8494, 0x817FCC5E])
    check("NodeID", a.r(NODE_ID), 0xC800FFC1)
    a.phy_write(7, 2)
    check("PHY port 2: a child, connected", a.phy_read(8), 0xFE)
    check("PHY port 2: S400", a.phy_read(9) >> 5, 2)
    a.w(INT_CLEAR, 0xFFFFFFFF)
    gap = 1 << 22 | 5 << 16
    check("PHY packet", a.send([0xE << 4, gap, gap ^ 0xFFFFFFFF]), COMPLETE)
    a.bus_reset(5)
    check("self-IDs as on a real machine", a.self_ids(),
          [0x80058494, 0x8145CC5E])
    a.w(INT_CLEAR, 0xFFFFFFFF)
    a.w(LINK_SET, RCV_PHY)
    buf = a.receive(ARRQ)
    check("ping", a.send([0xE << 4, 0, 0xFFFFFFFF]), COMPLETE)
    check("self-ID as the answer", q.quads(buf, 3),
          [0xE0, 0x80058494, 0x7FFA7B6B])
    a.phy_write(8, 1)
    q.step(RESET)
    check("self-IDs with the port disabled", a.self_ids(), [0x807FCC56])
    q.close()


def two_nodes(qemu, *args):
    q = QTest(qemu, "-device", "ohci1394,bus=pci.2,addr=2,port=0,peer-port=0,"
              "peer=/machine/firewire,guid=0x1122334455667788", *args)
    a, b = Fw(q, 5, 14, 0x100000), Fw(q, 1, 2, 0x200000)
    check("second controller", b.conf(0), 0x0042106B)
    a.start()
    b.start()
    b.receive(ARRQ)
    a.bus_reset(0xBF)           # a wants to be the root
    check("self-IDs", [len(a.self_ids()), a.self_ids() == b.self_ids()],
          [2, True])
    check("nodes", [a.node(), b.node()], [1, 0])
    for f in a, b:
        f.w(INT_CLEAR, 0xFFFFFFFF)
    q.step(1000)
    return q, a, b


def test_async(qemu):
    print("== FireWire, asynchronous")
    q, a, b = two_nodes(qemu)
    buf = b.mem + 0x4000
    got = q.quads(buf, 4)
    check("the bus reset packet", [got[0], got[2], got[3] >> 16 & 0x1F],
          [0xE0, b.r(SELF_ID_COUNT) & 0xFF0000, BUS_RESET])

    q.write(0x300000, bytes(range(1, 17)))
    check("no filter lets it through", a.request(0, 4, 0x300000), MISSING_ACK)
    b.w(ASYNC_FILTER, 1 << 31)
    b.w(PHYS_FILTER + 8, 1 << 1)

    resp = a.receive(ARRS)
    check("physical read of a quadlet", a.request(0, 4, 0x300000), PENDING)
    got = q.quads(resp, 5)
    check("its response", [got[0], got[1], got[3], got[4] >> 16 & 0x1F],
          [0xFFC15560, 0xFFC00000, 0x04030201, COMPLETE])
    check("RSPkt", a.r(INT_SET) & I_RSPKT, I_RSPKT)

    resp = a.receive(ARRS)
    check("physical read of a block", a.request(0, 5, 0x300002, 6 << 16),
          PENDING)
    check("its response", q.read(resp + 12, 12),
          bytes([0, 0, 6, 0, 3, 4, 5, 6, 7, 8, 0, 0]))
    resp = a.receive(ARRS)
    check("physical read of unmapped memory",
          a.request(0, 5, 0x3FF00000 | 1 << 30, 8 << 16), PENDING)
    check("data error", q.quads(resp + 4, 1)[0] >> 12 & 0xF, 5)
    check("a read that is too long",
          a.request(0, 5, 0x300000, 4096 << 16), TYPE_ERROR)

    resp = a.receive(ARRS)
    check("physical write of a quadlet",
          a.request(0, 0, 0x300100, 0x44332211), PENDING)
    check("its response", q.quads(resp, 2), [0xFFC15520, 0xFFC00000])
    check("the memory", q.read(0x300100, 4), bytes([0x11, 0x22, 0x33, 0x44]))
    b.w(HCC_SET, POSTED)
    check("posted write of a block",
          a.request(0, 1, 0x300201, 5 << 16, b"hello"), COMPLETE)
    check("the memory", q.read(0x300200, 8), b"\0hello\0\0")
    check("posted write to unmapped memory",
          a.request(0, 1, UNMAPPED, 8 << 16, bytes(8)), COMPLETE)
    check("postedWriteErr", b.r(INT_SET) & I_POSTED_ERR, I_POSTED_ERR)
    check("its address", b.r(PW_HI) << 32 | b.r(PW_LO), 0xFFC100007FF00000)
    check("physical write to the registers of the controller",
          a.request(0, 1, b.bar + ASYNC_FILTER + 4, 4 << 16, b"\xff" * 4),
          PENDING)
    check("had no effect", b.r(ASYNC_FILTER), 1 << 31)

    resp = a.receive(ARRS)
    check("lock of BANDWIDTH_AVAILABLE",
          a.request(0, 9, 0xFFFFF0000220, 8 << 16 | 2,
                    struct.pack(">II", 0x1333, 0x1000)), PENDING)
    check("the old value", struct.unpack(">I", q.read(resp + 16, 4))[0],
          0x1333)
    resp = a.receive(ARRS)
    a.request(0, 4, 0xFFFFF0000220)
    check("the new value", struct.unpack(">I", q.read(resp + 12, 4))[0],
          0x1000)
    for off, val in ((4, 0x31333934), (0xC, 0x11223344), (0x10, 0x55667788)):
        resp = a.receive(ARRS)
        a.request(0, 4, 0xFFFFF0000400 + off)
        check("configuration ROM at 0x%x" % off,
              struct.unpack(">I", q.read(resp + 12, 4))[0], val)

    buf = b.receive(ARRQ, 0x40)
    check("request for software", a.request(0, 0, 0xFFFFE0000000, 0x12345678),
          PENDING)
    got = q.quads(buf, 5)
    check("what software gets", got[:4],
          [0xFFC05500, 0xFFC1FFFF, 0xE0000000, 0x12345678])
    check("RQPkt", b.r(INT_SET) & I_RQPKT, I_RQPKT)
    check("a write that needs no response",
          a.request(0, 0, 0x00FF00000000, 1), COMPLETE)
    check("fills up the buffer", a.request(0, 0, 0xFFFFE0000000, 1), PENDING)
    check("no more room", a.request(0, 0, 0xFFFFE0000000, 1), BUSY)
    b.stop(ARRQ)
    check("nobody receives", a.request(0, 0, 0xFFFFE0000000, 1), MISSING_ACK)

    # A buffer list that goes round in circles
    q.write_quads(b.mem + 0x3000, 2 << 28 | 0, 0, b.mem + 0x3001, 0)
    b.run(ARRQ, b.mem + 0x3001)
    check("endless list of empty buffers",
          a.request(0, 0, 0xFFFFE0000000, 1), BUSY)
    q.close()


def it_program(a, chan, data, loop=False):
    desc, buf = a.mem + 0x5000, a.mem + 0x6000
    a.q.write(buf, data)
    a.q.write_quads(desc, 2 << 24 | 8, 0, desc | 3 if loop else 0, 0,
                    2 << 16 | 1 << 14 | chan << 8 | 0xA << 4 | 2,
                    len(data) << 16, 0, 0,
                    1 << 28 | 1 << 27 | ALWAYS | len(data), buf,
                    desc | 3 if loop else 0, 0)
    return desc


def test_isoch(qemu):
    print("== FireWire, isochronous")
    q, a, b = two_nodes(qemu)
    b.w(LINK_SET, TIMER_ENABLE)
    a.w(LINK_SET, TIMER_ENABLE | MASTER)
    header = 6 << 16 | 1 << 14 | 7 << 8 | 0xA2
    q.step(3 * CYCLE)
    check("the timers agree", a.r(TIMER) >> 12, b.r(TIMER) >> 12)
    ir, buf = b.mem + 0x5000, b.mem + 0x6000

    # Packet per buffer
    q.write_quads(ir, 3 << 28 | 1 << 27 | ALWAYS | 64, buf, 0, 64)
    b.w(IR0 + 0x10, 1 << 29 | 7)
    b.run(IR0, ir | 1, 1 << 30)
    desc = it_program(a, 7, b"abcdef")
    a.run(IT0, desc | 3)
    q.step(3 * CYCLE)
    check("transmit status", q.quads(desc + 0x2C, 1)[0] >> 16 & 0x1F, COMPLETE)
    check("transmit is done", a.r(IT0) & (ACTIVE | DEAD), 0)
    check("isochTx", a.r(IT_CLEAR - 4) & 1, 1)
    got = q.quads(ir + 0xC, 1)[0]
    check("packet per buffer: status and count",
          [got >> 16 & 0x1F, got & 0xFFFF], [COMPLETE, 64 - 14])
    check("packet per buffer: header and data",
          [q.quads(buf + 4, 1)[0], q.read(buf + 8, 6)], [header, b"abcdef"])
    check("isochRx", b.r(IR_CLEAR - 4) & 1, 1)

    # Buffer fill
    b.w(IR0 + 4, 0xFFFFFFFF)
    q.write(buf, bytes(64))
    q.write_quads(ir, 2 << 28 | 1 << 27 | ALWAYS | 64, buf, 0, 64)
    b.run(IR0, ir | 1, 1 << 31 | 1 << 30)
    a.run(IT0, desc | 3)
    q.step(3 * CYCLE)
    check("buffer fill: header, data and what is left",
          [q.quads(buf, 1)[0], q.read(buf + 4, 8),
           q.quads(ir + 0xC, 1)[0] & 0xFFFF],
          [header, b"abcdef\0\0", 48])

    # Dual buffer
    b.w(IR0 + 4, 0xFFFFFFFF)
    q.write(buf, bytes(64))
    q.write_quads(ir, ALWAYS | 8, 8 << 16 | 32, 0, 8 << 16 | 32,
                  0, buf, buf + 0x100, 0)
    b.run(IR0, ir | 2, 1 << 27 | 1 << 30)
    a.run(IT0, desc | 3)
    q.step(3 * CYCLE)
    check("dual buffer: header, data and what is left",
          [q.quads(buf + 4, 1)[0], q.read(buf + 0x100, 6),
           q.quads(ir + 0xC, 1)[0]], [header, b"abcdef", 26])

    # A different channel, and then several of them
    b.w(IR0 + 4, 0xFFFFFFFF)
    q.write_quads(ir, 3 << 28 | 1 << 27 | ALWAYS | 64, buf, 0, 64)
    b.w(IR0 + 0x10, 1 << 29 | 8)
    b.run(IR0, ir | 1)
    a.run(IT0, desc | 3)
    q.step(3 * CYCLE)
    check("not our channel", q.quads(ir + 0xC, 1)[0], 64)
    b.w(IR0 + 4, 0xFFFFFFFF)
    b.w(0x78, 1 << 7)
    b.run(IR0, ir | 1, 1 << 28)
    a.run(IT0, desc | 3)
    q.step(3 * CYCLE)
    check("multichannel", q.quads(ir + 0xC, 1)[0] & 0xFFFF, 58)
    b.stop(IR0)

    # Wait for a cycle
    now = a.r(TIMER) >> 12
    match = (now >> 13 & 3) << 13 | (now & 0x1FFF) + 10
    a.w(IT0 + 4, 0xFFFFFFFF)
    a.w(IT0 + 0xC, it_program(a, 7, b"abcdef") | 3)
    a.w(IT0, 1 << 31 | match << 16 | RUN)
    q.step(5 * CYCLE)
    check("still waiting", q.quads(desc + 0x2C, 1)[0], 0)
    q.step(7 * CYCLE)
    check("sent in that cycle", q.quads(desc + 0x2C, 1)[0] & 0x1FFF,
          match & 0x1FFF)

    it_program(a, 7, b"x" * 100, loop=True)
    a.run(IT0, desc | 3)
    q.step(40 * CYCLE)
    check("a program with a loop", a.r(IT0) & (ACTIVE | DEAD), ACTIVE)
    a.stop(IT0)
    a.run(IT0, UNMAPPED | 1)
    q.step(2 * CYCLE)
    check("program in unmapped memory", a.r(IT0) & (DEAD | 0x1F),
          DEAD | DESCRIPTOR_READ)
    a.stop(IT0)
    a.w(LINK_CLEAR, MASTER)
    b.w(INT_CLEAR, 0xFFFFFFFF)
    q.step(3 * CYCLE)
    check("the master is gone", b.r(INT_SET) & I_CYCLE_LOST, I_CYCLE_LOST)
    q.close()


# The DART of U3, whose registers and table are big endian
DART_CNTL, DART_EXCP = 0xF8033000, 0xF8033010
DART_ENABLE, DART_VALID = 0x200, 0x80000000
DART_HT, DART_WRITE, DART_BOUNDS, DART_ENTRY = 8, 4, 2, 1
DART_TABLE, DART_SHIFT = 0x800000, 0x400000
INVALID = 0x3F0000              # an entry that is not valid
BEYOND = 0x400000               # after the end of the table


def dart_exception(q):
    return int(q.cmd("readl 0x%x" % DART_EXCP)[1], 0)


def dart_on(q):
    """Everything is 4MB higher up in memory than the devices see it"""
    q.cmd("memset 0x100000 0x300000 0x0")
    q.write(DART_TABLE, b"".join(
        struct.pack(">I", DART_VALID | page + (DART_SHIFT >> 12)
                    if 0x100 <= page < 0x3F0 else 0) for page in range(0x400)))
    q.cmd("writel 0x%x 0x%x" % (DART_CNTL, DART_TABLE | DART_ENABLE | 1))
    q.dma = DART_SHIFT


def dart_untouched(q):
    """What the devices see at an address is not what is there in memory"""
    q.dma = 0
    clean = not any(q.read(0x100000, 0x300000))
    q.dma = DART_SHIFT
    check("nothing at the DMA addresses", clean, True)
    check("no exception", dart_exception(q), 0)


def dart_firewire(q, a, b):
    a.bus_reset(0xBF)
    check("self-IDs", [len(a.self_ids()), a.self_ids() == b.self_ids()],
          [2, True])
    for f in a, b:              # nothing is sent while busReset is set
        f.w(INT_CLEAR, 0xFFFFFFFF)
    b.w(ASYNC_FILTER, 1 << 31)
    b.w(PHYS_FILTER + 8, 1 << 1)
    q.write(0x300000, bytes(range(1, 9)))
    resp = a.receive(ARRS)
    check("physical read of a block", a.request(0, 5, 0x300000, 8 << 16),
          PENDING)
    check("its response", q.read(resp + 16, 8), bytes(range(1, 9)))
    check("physical write of a block",
          a.request(0, 1, 0x300100, 8 << 16, b"physical"), PENDING)
    check("the memory", q.read(0x300100, 8), b"physical")

    b.w(LINK_SET, TIMER_ENABLE)
    a.w(LINK_SET, TIMER_ENABLE | MASTER)
    q.step(3 * CYCLE)
    ir, buf = b.mem + 0x5000, b.mem + 0x6000
    q.write_quads(ir, 3 << 28 | 1 << 27 | ALWAYS | 64, buf, 0, 64)
    b.w(IR0 + 0x10, 1 << 29 | 7)
    b.run(IR0, ir | 1, 1 << 30)
    a.run(IT0, it_program(a, 7, b"abcdef") | 3)
    q.step(3 * CYCLE)
    check("isochronous data", q.read(buf + 8, 6), b"abcdef")
    b.stop(IR0)


def dart_firewire_errors(q, a, b):
    a.run(ATRQ, INVALID | 2)
    check("descriptor without a valid entry", a.r(ATRQ) & (DEAD | 0x1F),
          DEAD | DESCRIPTOR_READ)
    check("its exception", dart_exception(q), INVALID | DART_HT | DART_ENTRY)
    a.stop(ATRQ)
    a.run(ATRQ, BEYOND | 2)
    check("descriptor beyond the table", a.r(ATRQ) & (DEAD | 0x1F),
          DEAD | DESCRIPTOR_READ)
    check("its exception", dart_exception(q), BEYOND | DART_HT | DART_BOUNDS)
    a.stop(ATRQ)
    b.w(HCC_SET, POSTED)
    b.w(INT_CLEAR, 0xFFFFFFFF)
    a.request(0, 1, INVALID, 8 << 16, bytes(8))
    check("postedWriteErr", b.r(INT_SET) & I_POSTED_ERR, I_POSTED_ERR)
    check("its exception", dart_exception(q),
          INVALID | DART_HT | DART_WRITE | DART_ENTRY)


def dart_ohci(q, name, f):
    """The frame number in the HCCA: OHCI specification for USB 1.0a, 4.4"""
    q.write(0x310000, bytes(0x100))
    f.w(0x04, 0)
    f.w(0x18, 0x310000)
    f.w(0x04, 2 << 6)           # operational
    for _ in range(5):
        q.step(1000000)
    f.w(0x04, 0)
    check("%s: frame number" % name,
          q.quads(0x310080, 1)[0] & 0xFFFF != 0, True)


def ehci_port(q, f):
    f.w(0x60, 1)
    f.w(0x64, 1 << 12 | 1 << 8)     # reset the port
    q.step(50000000)
    f.w(0x64, 1 << 12)
    check("EHCI: the port is enabled", f.r(0x64) & 5, 5)


def ehci_descriptor(q, f):
    """Read the device descriptor of the mouse: EHCI specification 1.0, 3.5
    and 3.6, for the queue head and the transfer descriptors"""
    qh, setup, data = 0x320000, 0x320080, 0x3200C0
    q.write_quads(qh, qh | 2, 64 << 16 | 1 << 15 | 1 << 14 | 2 << 12,
                  1 << 30, 0, setup, 1, *[0] * 6)
    q.write_quads(setup, data, 1, 8 << 16 | 3 << 10 | 2 << 8 | 0x80, 0x321000,
                  0, 0, 0, 0)
    q.write_quads(data, 1, 1, 1 << 31 | 18 << 16 | 3 << 10 | 1 << 8 | 0x80,
                  0x321100, 0, 0, 0, 0)
    q.write(0x321000, bytes([0x80, 6, 0, 1, 0, 0, 18, 0]))
    q.write(0x321100, bytes(18))
    f.w(0x38, qh)
    f.w(0x20, 1 << 5 | 1)       # asynchronous schedule, run
    for _ in range(10):
        q.step(1000000)
    check("EHCI: the transfers are done",
          [q.quads(d + 8, 1)[0] & 0xFF for d in (setup, data)], [0, 0])
    check("EHCI: a device descriptor", q.read(0x321100, 2), bytes([18, 1]))


def dart_ehci(q, f):
    ehci_port(q, f)
    ehci_descriptor(q, f)


def test_ehci_errors(qemu):
    """A schedule with an address without memory halts the controller with a
    host system error, and it can be started again"""
    print("== EHCI, addresses without memory")
    q = QTest(qemu, "-device", "usb-mouse,usb_version=2,bus=usb-bus.2,port=1")
    f = PCIFunc(q, 4, 11, 2).enable()
    ehci_port(q, f)
    qh, frames = 0x330000, 0x340000
    ASYNC, PERIODIC = 1 << 5, 1 << 4
    chars = 64 << 16 | 1 << 14 | 2 << 12
    head = chars | 1 << 15
    cases = [
        # name, schedule, its address, frame list entry, queue head
        ("asynchronous list", ASYNC, UNMAPPED, 1, None),
        ("next queue head", ASYNC, qh, 1, (UNMAPPED | 2, head, 1)),
        ("qTD", ASYNC, qh, 1, (qh | 2, head, UNMAPPED)),
        ("no head, next queue head", ASYNC, qh, 1, (UNMAPPED | 2, chars, 1)),
        ("frame list", PERIODIC, UNMAPPED, 1, None),
        ("periodic queue head", PERIODIC, frames, UNMAPPED | 2, None),
        ("periodic qTD", PERIODIC, frames, qh | 2, (1, chars, UNMAPPED)),
        ("iTD", PERIODIC, frames, UNMAPPED, None),
        ("siTD", PERIODIC, frames, UNMAPPED | 4, None),
    ]
    for name, sched, base, entry, queue in cases:
        if queue:
            q.write_quads(qh, queue[0], queue[1], 1 << 30 | 1, 0, queue[2], 1,
                          *[0] * 6)
        q.write_quads(frames, *[entry] * 1024)
        f.w(0x24, 0x3F)
        f.w(0x34 if sched == PERIODIC else 0x38, base)
        f.w(0x20, sched | 1)
        for _ in range(10):
            q.step(1000000)
        # host system error and halted; run is clear
        check("EHCI: %s: halted" % name,
              [f.r(0x24) & (1 << 12 | 1 << 4), f.r(0x20) & 1],
              [1 << 12 | 1 << 4, 0])
        f.w(0x20, 0)
        f.w(0x24, 0x3F)
        q.step(1000000)
        ehci_descriptor(q, f)
        f.w(0x20, 0)
        for _ in range(3):
            q.step(1000000)
    q.close()


def test_dart(qemu):
    print("== DMA through the DART")
    q, a, b = two_nodes(qemu, "-device",
                        "usb-mouse,usb_version=2,bus=usb-bus.2,port=1")
    b.stop(ARRQ)
    dart_on(q)
    dart_firewire(q, a, b)
    dart_ohci(q, "K2 USB", PCIFunc(q, 3, 8).enable())
    for i in range(2):
        dart_ohci(q, "uPD720101 function %d" % i,
                  PCIFunc(q, 4, 11, i).enable())
    dart_ehci(q, PCIFunc(q, 4, 11, 2).enable())
    dart_untouched(q)
    dart_firewire_errors(q, a, b)
    q.close()


def test_random(qemu):
    """Neither a crash nor an endless loop, whatever the guest does"""
    print("== FireWire, random values")
    rnd = random.Random(1394)
    q, a, b = two_nodes(qemu)
    regs = (list(range(0, 0x124, 4)) + [ATRQ, ATRS, ARRQ, ARRS] * 8 +
            [c + 0xC for c in (ATRQ, ATRS, ARRQ, ARRS)] * 8 +
            [IT0 + i for i in range(0, 0x80, 4)] +
            [IR0 + i for i in range(0, 0x100, 4)])

    def value():
        kind = rnd.randrange(5)
        if kind == 0:           # a descriptor block
            return 0x100000 | rnd.randrange(64) << 4 | rnd.randrange(10)
        if kind == 1:
            return 1 << rnd.randrange(32)
        if kind == 2:           # something a descriptor or a header has
            return (rnd.choice((0, 1, 2, 3, 8)) << 28 |
                    rnd.choice((0, 0, 2, 6)) << 24 | 3 << 20 |
                    rnd.choice((0, 4, 8, 12, 16, 64, 0xFFFF)))
        if kind == 3:
            return (0xFFC0 | rnd.randrange(3)) << 16 | rnd.randrange(16) << 4
        return rnd.getrandbits(32)

    for i in range(6000):
        f = rnd.choice((a, b))
        if i % 200 == 0:
            for g in a, b:
                g.w(HCC_CLEAR, 0xFFFFFFFF)
                g.w(HCC_SET, LPS | LINK_ENABLE)
                g.w(INT_CLEAR, 0xFFFFFFFF)
                g.w(LINK_SET, TIMER_ENABLE | MASTER)
            q.step(RESET)
        if i % 4 == 0:
            q.write_quads(0x100000 | rnd.randrange(64) << 4,
                          *[value() for _ in range(16)])
        reg, val = rnd.choice(regs), value()
        if reg == HCC_SET:
            val &= ~SOFT_RESET
        if reg >= ATRQ and not reg & 0xF:
            val |= RUN
        f.w(reg, val)
        f.r(rnd.choice(regs))
        if i % 3 == 0:
            q.step(rnd.choice((100, CYCLE, 5 * CYCLE)))
    a.start()
    a.bus_reset()
    check("it still works", len(a.self_ids()), 2)
    q.close()


def main():
    for test in (test_usb, test_registers, test_display, test_async,
                 test_isoch, test_dart, test_ehci_errors, test_random):
        test(sys.argv[1])
    sys.exit(not ok)


main()
