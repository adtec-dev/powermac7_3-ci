#!/usr/bin/env python3
"""k2_ata.py qemu-system-ppc64: DMA of a disk on the ATA controller of K2

Without a firmware or an OS, with and without the DART in between.
"""
import os
import sys
import tempfile

from u3_dart import (ATA_BAR, ATA_BRIDGE, ATA_DBDMA, ATA_SLOT, CNTL,
                     COMMANDS, ENTRY, EXCP, HT, RUN, STOP, TABLE, VALID, WRITE,
                     Machine)
from u3_i2c import check

DBDMA_CONTROL, DBDMA_CMDPTR = ATA_DBDMA, ATA_DBDMA + 0xC
TASKFILE = ATA_BAR + 0x2000
IRQ_REG, IRQ_DISK = TASKFILE + 0x300, 0x40000000
ACTIVE, DEAD = 0x400, 0x800
OUTPUT_LAST, INPUT_MORE, INPUT_LAST, NOP = 0x1000, 0x2000, 0x3000, 0x6000
BRANCH_ALWAYS = 0x000C
READ_DMA, WRITE_DMA = 0xC8, 0xCA
SECTOR = 512
SIZE = 1 << 20


class ATA(Machine):
    def reg(self, n, val):
        self.cmd("writeb 0x%x 0x%x" % (TASKFILE + n * 16, val))

    def status(self):
        return int(self.cmd("readb 0x%x" % (TASKFILE + 7 * 16))[1], 0)

    def read_mem(self, addr, size):
        return bytes.fromhex(self.cmd("read 0x%x 0x%x" % (addr, size))[1][2:])

    def write_mem(self, addr, data):
        self.cmd("write 0x%x 0x%x 0x%s" % (addr, len(data), data.hex()))

    def program(self, commands, pointer):
        """commands of (command, count, address, branch), and then a STOP"""
        words = []
        for command, count, addr, branch in commands + [(STOP, 0, 0, 0)]:
            words += [command << 16 | count, addr, branch, 0]
        for i, word in enumerate(words):
            self.wr32(COMMANDS + i * 4, word)
        self.wr32(DBDMA_CONTROL, RUN << 16)
        self.wr32(DBDMA_CMDPTR, pointer)

    def run(self):
        self.wr32(DBDMA_CONTROL, RUN << 16 | RUN)

    def wait(self):
        for _ in range(2000):
            status = self.rd32(DBDMA_CONTROL)
            if not status & ACTIVE:
                return status
            self.cmd("clock_step 1000")
        return status

    def ata(self, command, lba, sectors):
        for n, val in ((6, 0xE0 | lba >> 24), (2, sectors), (3, lba & 0xFF),
                       (4, lba >> 8 & 0xFF), (5, lba >> 16 & 0xFF),
                       (7, command)):
            self.reg(n, val)


def main():
    data = b"".join(i.to_bytes(4, "big") for i in range(SIZE // 4))
    with tempfile.TemporaryDirectory() as tmp:
        disk = os.path.join(tmp, "disk")
        with open(disk, "wb") as f:
            f.write(data)
        ok = run_tests(ATA(sys.argv[1], args=(
            "-nic", "none", "-m", "512",
            "-drive", "file=%s,format=raw,if=ide,index=2" % disk)), data)
        with open(disk, "rb") as f:
            new = f.read()
    at = 100 * SECTOR
    ok &= check("written to the disk", new[at:at + 8192] == data[:8192], True)
    ok &= check("and nothing else", new[:at] == data[:at] and
                new[at + 8192:] == data[at + 8192:], True)
    sys.exit(not ok)


def run_tests(q, data):
    q.map_device(ATA_BRIDGE, ATA_SLOT, ATA_BAR, 0x100000)

    # The disk asks first, and then the channel is started; and the reverse
    ok = True
    for name, ata_first in (("disk first", True), ("channel first", False)):
        q.cmd("memset 0x200000 0x3000 0x0")
        q.program([(INPUT_MORE, 4096, 0x202000, 0),
                   (INPUT_LAST, 4096, 0x200000, 0)], COMMANDS)
        if ata_first:
            q.ata(READ_DMA, 8, 16)
            q.run()
        else:
            q.run()
            q.ata(READ_DMA, 8, 16)
        ok &= check("read, " + name, q.wait() & (RUN | ACTIVE | DEAD), RUN)
        ok &= check("disk interrupt", q.rd32(IRQ_REG) & IRQ_DISK, IRQ_DISK)
        ok &= check("disk status", hex(q.status()), "0x50")
        ok &= check("data", q.read_mem(0x202000, 4096) +
                    q.read_mem(0x200000, 4096) == data[4096:12288], True)
        ok &= check("nothing between", any(q.read_mem(0x201000, 4096)), False)
        ok &= check("command status", hex(q.rd32(COMMANDS + 12)),
                    "0x84000000")

    # One command for two pages that are apart in memory
    q.map(0x10, VALID | COMMANDS >> 12)
    q.map(0x20, VALID | 0x210)
    q.map(0x21, VALID | 0x205)
    q.map(0x30, 0)
    q.map(0x31, 0)
    q.enable(TABLE, 1)
    q.program([(INPUT_LAST, 8192, 0x20000, 0)], 0x10000)
    q.ata(READ_DMA, 64, 16)
    q.run()
    ok &= check("read through the DART", q.wait() & (RUN | ACTIVE | DEAD), RUN)
    at = 64 * SECTOR
    ok &= check("data", q.read_mem(0x210000, 4096) +
                q.read_mem(0x205000, 4096) == data[at:at + 8192], True)

    q.write_mem(0x210000, data[:4096])
    q.write_mem(0x205000, data[4096:8192])
    q.program([(OUTPUT_LAST, 8192, 0x20000, 0)], 0x10000)
    q.ata(WRITE_DMA, 100, 16)
    q.run()
    ok &= check("write through the DART", q.wait() & (RUN | ACTIVE | DEAD),
                RUN)
    ok &= check("no exception", q.r32(EXCP), 0)

    q.cmd("memset 0x30000 0x2000 0x0")
    q.program([(INPUT_LAST, 8192, 0x30000, 0)], 0x10000)
    q.ata(READ_DMA, 64, 16)
    q.run()
    ok &= check("read to an invalid entry ends", q.wait() & ACTIVE, 0)
    ok &= check("nothing at the DMA address", any(q.read_mem(0x30000, 8192)),
                False)
    ok &= check("exception", q.r32(EXCP) & 0xFFF, HT | WRITE | ENTRY)

    q.program([], 0x30000)
    q.run()
    ok &= check("no commands, dead channel", q.wait() & (ACTIVE | DEAD), DEAD)

    # Commands without an end must not stop QEMU, and can be stopped
    q.w32(CNTL, 0)
    q.program([(NOP | BRANCH_ALWAYS, 0, 0, COMMANDS)], COMMANDS)
    q.run()
    for _ in range(100):
        q.cmd("clock_step 1000")
    ok &= check("endless loop is active", q.rd32(DBDMA_CONTROL) & ACTIVE,
                ACTIVE)
    q.wr32(DBDMA_CONTROL, RUN << 16)
    ok &= check("and stops", q.rd32(DBDMA_CONTROL) & (RUN | ACTIVE), 0)

    # A request without a disk to answer it
    q.reg(6, 0xF0)
    q.program([(INPUT_LAST, 512, 0x200000, 0)], COMMANDS)
    q.run()
    q.cmd("clock_step 1000")
    q.wr32(DBDMA_CONTROL, RUN << 16)
    ok &= check("no disk, stops", q.rd32(DBDMA_CONTROL) & (RUN | ACTIVE), 0)

    # The image is read back, so let QEMU write it out
    q.reg(6, 0xE0)
    q.reg(7, 0xE7)
    q.cmd("clock_step 1000000")
    q.close()
    return ok


if __name__ == "__main__":
    main()
