#!/usr/bin/env python3
"""k2.py qemu-system-ppc64: look at the registers of the K2 over qtest"""
import sys

from u3_i2c import IER, QTest, check, read_linux, read_netbsd, start, write

HT_CONFIG = 0xF2000000
TYPE1 = 0x01000000
MACIO = 0x80000000
GMAC = 0x80200000

ESCC_A, ESCC_LEGACY_A = MACIO + 0x13020, MACIO + 0x12004
GPIO = MACIO + 0x50
MPIC_I2C = MACIO + 0x40000 + 0x10000 + 0x1A * 0x20
MIF_FRAME = GMAC + 0x620C
TX_RING, RX_RING, TX_BUF, RX_BUF = 0x10000, 0x11000, 0x12000, 0x13000


def swap(val):
    return int.from_bytes(val.to_bytes(4, "little"), "big")


class K2(QTest):
    def rd8(self, addr):
        return int(self.cmd("readb 0x%x" % addr)[1], 0)

    def wr8(self, addr, val):
        self.cmd("writeb 0x%x 0x%x" % (addr, val))

    # qtest has the byte order of the CPU, and K2 the other one
    def rd32(self, addr):
        return swap(int(self.cmd("readl 0x%x" % addr)[1], 0))

    def wr32(self, addr, val):
        self.cmd("writel 0x%x 0x%x" % (addr, swap(val)))

    def map_device(self, bridge, slot, base, size):
        """What the firmware does: let the BAR of a device through a bridge"""
        up = HT_CONFIG + (bridge << 11)
        dev = HT_CONFIG + TYPE1 + (bridge << 16) + (slot << 11)
        self.wr32(up + 0x18, bridge << 16 | bridge << 8)
        self.wr32(up + 0x20, (base + size - 1) & 0xFFF00000 | base >> 16)
        self.wr32(up + 0x04, 6)
        self.wr32(dev + 0x10, base)
        self.wr32(dev + 0x04, 6)
        return dev

    def mii(self, phy, reg):
        self.wr32(MIF_FRAME, 0x60020000 | phy << 23 | reg << 18)
        return self.rd32(MIF_FRAME) & 0xFFFF


def check_macio(q):
    ok = check("GPIO 1 is up", q.rd8(GPIO + 8 + 1), 2)
    ok &= check("no plug in the headphones jack", q.rd8(GPIO + 8 + 15), 2)
    ok &= check("GPIO 50 at reset", q.rd8(GPIO + 8 + 50), 0)
    q.wr8(GPIO + 8 + 50, 5)
    ok &= check("GPIO 50 as an output", q.rd8(GPIO + 8 + 50), 7)
    q.wr8(GPIO + 8 + 15, 0x80)
    ok &= check("GPIO 15 with both edges", q.rd8(GPIO + 8 + 15), 0x82)

    q.wr32(MACIO + 0x3C, 0x00400000)
    ok &= check("FCR1 keeps a bit", q.rd32(MACIO + 0x3C), 0x00400000)
    ok &= check("fan at rest", q.rd32(MACIO + 0x2C) & 0xFFFF, 0)
    q.wr32(MACIO + 0x30, 0x40)
    ok &= check("duty cycle", q.rd32(MACIO + 0x30), 0x40)
    ok &= check("fan turns", (q.rd32(MACIO + 0x2C) & 0xFFFF) != 0, True)
    q.wr32(MACIO + 0x2C, 0)
    ok &= check("and is not set by hand",
                (q.rd32(MACIO + 0x2C) & 0xFFFF) != 0, True)

    q.wr8(ESCC_A, 12)
    q.wr8(ESCC_A, 0x55)
    q.wr8(ESCC_LEGACY_A, 12)
    return ok & check("legacy ESCC port A", q.rd8(ESCC_LEGACY_A), 0x55)


def check_pmu(q):
    """Ask the PMU for its version, a byte at a time over the VIA"""
    via = MACIO + 0x16000
    port_b, dir_b, shift, control = via, via + 0x400, via + 0x1400, via + 0x1600

    def handshake():
        q.wr8(port_b, 0)            # TREQ is low when it is asserted
        q.wr8(port_b, 0x10)

    q.wr8(dir_b, 0x10)
    q.wr8(control, 0x1C)            # shift out
    q.wr8(shift, 0xEA)
    handshake()
    q.wr8(control, 0x0C)            # and in
    handshake()
    return check("version of the PMU", q.rd8(shift), 12)


def check_u3(q):
    """It has the byte order of the CPU"""
    ok = check("version of U3", int(q.cmd("readl 0xf8000000")[1], 0), 0x35)
    q.cmd("writel 0xf8000070 2")
    return ok & check("U3 keeps the state of the firmware",
                      int(q.cmd("readl 0xf8000070")[1], 0), 2)


def check_i2c(q):
    ok = check("TAS3004 volume", write(q, 0, 0x6A, [4, 1, 2, 3, 4, 5, 6]),
               True)
    ok &= check("and back", read_linux(q, 0, 0x6A, 7), [4, 1, 2, 3, 4, 5, 6])
    write(q, 0, 0x6A, [0x40, 1])
    ok &= check("the last seven", read_netbsd(q, 0, 0x6A, 7),
                [2, 3, 4, 5, 6, 0x40, 1])
    ok &= check("no cereal", write(q, 1, 0xC0, [0]), False)

    q.wr32(MPIC_I2C, 0x00480010)
    q.wr(IER, 0xF)
    start(q, 0, 0x6A)
    return ok & check("interrupt at the K2 MPIC",
                      q.rd32(MPIC_I2C) >> 30 & 1, 1)


def check_phy(q):
    ok = check("PHY ID", (q.mii(1, 2), q.mii(1, 3)), (0x20, 0x62E0))
    ok &= check("no PHY at 0", q.mii(0, 2), 0xFFFF)
    return ok & check("1000BASE-T", q.mii(1, 0x19), 0x700)


def check_gmac_loop(q, dma=0):
    """Send a frame to itself; its checksum is to start after its end. The
    device sees the memory that much higher up."""
    frame = bytes([0xFF] * 6 + list(range(54)))
    descs = ((TX_RING, 3 << 30 | len(frame), TX_BUF),
             (RX_RING, 0, RX_BUF))
    for ring, word, buf in descs:
        desc = word.to_bytes(8, "little") + (buf + dma).to_bytes(8, "little")
        q.cmd("write 0x%x 16 0x%s" % (ring, desc.hex()))
    q.cmd("write 0x%x %d 0x%s" % (TX_BUF, len(frame), frame.hex()))

    for reg, val in ((0x6028, 0xFFFFFFFF),              # no MAC interrupts
                     (0x2008, TX_RING + dma), (0x200C, 0), (0x2004, 1),
                     (0x4004, RX_RING + dma), (0x4008, 0),
                     (0x4000, 1 | 100 << 13),
                     (0x603C, 2), (0x6054, 1522), (0x6030, 1), (0x6034, 1),
                     (0x4100, 4)):
        q.wr32(GMAC + reg, val)
    ok = check("masked MAC interrupts", q.rd32(GMAC + 0xC) & 0x1C000, 0)
    q.wr32(GMAC + 0x2000, 1)
    ok &= check("frame is sent", q.rd32(GMAC + 0x2100), 1)
    ok &= check("and received", q.rd32(GMAC + 0x4104), 1)
    ok &= check("TX and RX status", q.rd32(GMAC + 0xC) & 0x16, 0x16)
    got = q.cmd("read 0x%x %d" % (RX_BUF, len(frame)))[1]
    ok &= check("as it was", got, "0x" + frame.hex())
    word = bytes.fromhex(q.cmd("read 0x%x 8" % RX_RING)[1][2:])
    return ok & check("length and checksum",
                      int.from_bytes(word[:4], "little"),
                      (len(frame) + 4) << 16)


def main():
    q = K2(sys.argv[1], MACIO + 0x18000, ("-nic", "user,model=sungem"))
    macio = q.map_device(3, 7, MACIO, 0x100000)
    ok = check("ID of mac-io", q.rd32(macio), 0x0041106B)
    gmac = q.map_device(6, 15, GMAC, 0x200000)
    ok &= check("ID of the GMAC", q.rd32(gmac), 0x004C106B)
    ok &= check("revision of the GMAC", q.rd32(gmac + 8) & 0xFF, 0)
    ok &= check_macio(q)
    ok &= check_pmu(q)
    ok &= check_u3(q)
    ok &= check_i2c(q)
    ok &= check_phy(q)
    ok &= check_gmac_loop(q)
    q.close()
    sys.exit(not ok)


if __name__ == "__main__":
    main()
