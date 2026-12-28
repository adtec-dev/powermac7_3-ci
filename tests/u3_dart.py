#!/usr/bin/env python3
"""u3_dart.py qemu-system-ppc64: DMA through the DART of U3 over qtest

The DMA is a STORE_WORD of a DBDMA channel of the K2 ATA controller and of the
mac-io, which are on HyperTransport, and the frame number that an OHCI
controller, put on the AGP bus for that, writes to its HCCA at 0x80 (OHCI 1.0a,
4.4).
"""
import sys

from k2 import GMAC, K2, MACIO, TX_RING, check_gmac_loop, swap
from u3_i2c import check

DART = 0xF8033000
CNTL, EXCP = DART, DART + 0x10
FLUSH, ENABLE = 0x400, 0x200
VALID = 0x80000000
HT, WRITE, BOUNDS, ENTRY = 8, 4, 2, 1

ATA_BRIDGE, ATA_SLOT = 5, 13
ATA_BAR = 0x80200000
ATA_DBDMA = ATA_BAR + 0x1000
MACIO_DBDMA = MACIO + 0x8000
DBDMA_CONTROL, DBDMA_CMDPTR = 0, 0xC
RUN = 0x8000
STORE_WORD_SYSTEM, STOP = 0x4600, 0x7000

AGP_ADDR, AGP_DATA = 0xF0800000, 0xF0C00000
OHCI_SLOT, OHCI_BAR = 16, 0xA0000000
OHCI_CONTROL, OHCI_HCCA = OHCI_BAR + 0x04, OHCI_BAR + 0x18
OHCI_OPERATIONAL, HCCA_FRAME = 0x80, 0x80

TABLE = 0x300000
COMMANDS = 0x110000         # where they are in memory
MARK = 0x11223344


class Machine(K2):
    """r32() and w32() have the byte order of the CPU and of U3"""

    def r32(self, addr):
        return int(self.cmd("readl 0x%x" % addr)[1], 0)

    def w32(self, addr, val):
        self.cmd("writel 0x%x 0x%x" % (addr, val))

    def agp_config(self, slot, reg, val):
        self.wr32(AGP_ADDR, 1 << slot | reg)
        # the low bits of the register come from this address
        self.wr32(AGP_DATA + (reg & 7), val)

    def store(self, commands, dest, dbdma=ATA_DBDMA):
        """have the channel, which sees its commands there, write a word"""
        for i, word in enumerate([STORE_WORD_SYSTEM << 16 | 4, dest, MARK, 0,
                                  STOP << 16, 0, 0, 0]):
            self.wr32(COMMANDS + i * 4, word)
        self.wr32(dbdma + DBDMA_CONTROL, RUN << 16)
        self.wr32(dbdma + DBDMA_CMDPTR, commands)
        self.wr32(dbdma + DBDMA_CONTROL, RUN << 16 | RUN)
        for _ in range(10):         # it runs from a bottom half
            self.cmd("clock_step 1000")
        self.wr32(dbdma + DBDMA_CONTROL, RUN << 16)

    def frames_from_agp(self, hcca):
        """let the OHCI controller run for a few frames of 1ms"""
        self.agp_config(OHCI_SLOT, 0x10, OHCI_BAR)
        self.agp_config(OHCI_SLOT, 0x04, 6)
        self.wr32(OHCI_CONTROL, 0)
        self.wr32(OHCI_HCCA, hcca)
        self.wr32(OHCI_CONTROL, OHCI_OPERATIONAL)
        for _ in range(5):
            self.cmd("clock_step 1000000")
        self.wr32(OHCI_CONTROL, 0)

    def map(self, page, entry, table=TABLE):
        self.w32(table + page * 4, entry)

    def enable(self, table, pages):
        self.w32(CNTL, table | ENABLE | pages)
        self.w32(CNTL, self.r32(CNTL) | FLUSH)


def check_gmac():
    """the rings and the buffers of the Ethernet, 64KB higher up for it"""
    q = Machine(sys.argv[1], args=("-nic", "user,model=sungem"))
    q.map_device(6, 15, GMAC, 0x200000)
    for page in range(TX_RING >> 12, (TX_RING >> 12) + 4):
        q.map(page + 0x10, VALID | page)
    q.enable(TABLE, 1)
    ok = check_gmac_loop(q, 0x10000)
    ok &= check("no exception", q.r32(EXCP), 0)
    q.close()
    return ok


def main():
    q = Machine(sys.argv[1], args=(
        "-nic", "none", "-m", "512", "-vga", "none",
        "-device", "pci-ohci,bus=pci.0,addr=0x10"))
    ok = check("off after a reset", q.r32(CNTL), 0)
    q.map_device(ATA_BRIDGE, ATA_SLOT, ATA_BAR, 0x100000)
    q.map_device(3, 7, MACIO, 0x100000)

    def test(name, want_at, want, commands, dest, dbdma=ATA_DBDMA):
        for addr in (0x20000, 0x30000, 0x210000, 0x220000, 0x400000):
            q.w32(addr, 0)
        q.store(commands, dest, dbdma)
        return check(name, q.r32(want_at), swap(want))

    ok &= test("bypass", 0x210000, MARK, COMMANDS, 0x210000)
    ok &= test("bypass for the mac-io", 0x210000, MARK, COMMANDS, 0x210000,
               MACIO_DBDMA)
    ok &= check("no exception", q.r32(EXCP), 0)

    # The first table: 4MB, the commands at 0x10000 and the data at 0x20000
    q.map(0x10, VALID | COMMANDS >> 12)
    q.map(0x20, VALID | 0x210)
    q.map(0x30, 0x220)
    q.enable(TABLE, 1)
    ok &= check("flush has ended", q.r32(CNTL), TABLE | ENABLE | 1)
    ok &= test("translated", 0x210000, MARK, 0x10000, 0x20000)
    ok &= check("nothing at the DMA address", q.r32(0x20000), 0)
    ok &= check("no exception", q.r32(EXCP), 0)

    ok &= test("translated for the mac-io", 0x210000, MARK, 0x10000, 0x20000,
               MACIO_DBDMA)
    ok &= check("nothing at the DMA address", q.r32(0x20000), 0)

    ok &= test("invalid entry", 0x220000, 0, 0x10000, 0x30000)
    ok &= check("nothing at the DMA address", q.r32(0x30000), 0)
    ok &= check("entry exception", hex(q.r32(EXCP)),
                hex(0x30000 | HT | WRITE | ENTRY))

    ok &= test("beyond the table", 0x400000, 0, 0x10000, 0x400000)
    ok &= check("bounds exception", hex(q.r32(EXCP)),
                hex(0x400000 | HT | WRITE | BOUNDS))

    q.map(0x20, VALID | 0x220)
    q.w32(CNTL, q.r32(CNTL) | FLUSH)
    ok &= test("changed entry", 0x220000, MARK, 0x10000, 0x20000)
    ok &= check("nothing at the old address", q.r32(0x210000), 0)

    # A size of 0 stands for 512 pages
    q.map(0x400, VALID | 0x210)
    q.enable(TABLE, 0)
    ok &= test("a table for 2GB", 0x210000, MARK, 0x10000, 0x400000)

    # Bases without memory: nothing there, and the registers of the DART
    for base in (0xE0000000, DART & ~0xFFF):
        q.enable(base, 1)
        ok &= test("no table at 0x%x" % base, 0x210000, 0, 0x10000, 0x20000)
        ok &= check("entry exception", q.r32(EXCP) & (HT | BOUNDS | ENTRY),
                    HT | ENTRY)

    # The AGP bus has the same table
    q.enable(TABLE, 1)
    for page in (0x20000, 0x220000):
        q.cmd("memset 0x%x 0x100 0x0" % page)
    q.frames_from_agp(0x20000)
    ok &= check("AGP translated", q.r32(0x220000 + HCCA_FRAME) != 0, True)
    ok &= check("nothing at the DMA address", q.r32(0x20000 + HCCA_FRAME), 0)
    q.frames_from_agp(0x30000)
    ok &= check("AGP exception, of a read", hex(q.r32(EXCP)),
                hex(0x30000 | ENTRY))

    q.w32(CNTL, 0)
    ok &= test("bypass again", 0x210000, MARK, COMMANDS, 0x210000)
    q.close()
    ok &= check_gmac()
    sys.exit(not ok)


if __name__ == "__main__":
    main()
