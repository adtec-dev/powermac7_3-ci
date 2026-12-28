#!/usr/bin/env python3
"""apm.py out: write an empty disk with the partition map of the real G5"""
import struct
import sys

SECTOR = 512
BLOCKS = 1875385008		# 960197124096 bytes
BZB_MAGIC = 0xabadbabe
PARTS = [
    # name, type, start, blocks, status
    (b'Apple', b'Apple_partition_map', 1, 63, 0x3),
    (b'NetBSD boot', b'Apple_HFS', 64, 262144, 0x40000033),
    (b'NetBSD root', b'NetBSD/macppc', 262208, 1866734192, 0x33),
    (b'NetBSD swap', b'Apple_UNIX_SVR2', 1866996400, 8388608, 0x33),
]


def entry(name, ptype, start, blocks, status):
    b = struct.pack('>2sHIII32s32sIII', b'PM', 0, len(PARTS), start, blocks,
                    name, ptype, 0, blocks, status)
    b = b.ljust(136, b'\0')	# up to pmBootArgs
    if name == b'NetBSD swap':
        # struct blockzeroblock: magic, cluster, type (3 is swap), inode
        b += struct.pack('>IBBH', BZB_MAGIC, 0, 3, 0)
    return b.ljust(SECTOR, b'\0')


def main():
    with open(sys.argv[1], 'wb') as f:
        f.write(struct.pack('>2sHI', b'ER', SECTOR, BLOCKS).ljust(SECTOR, b'\0'))
        for p in PARTS:
            f.write(entry(*p))
        f.truncate(BLOCKS * SECTOR)


if __name__ == '__main__':
    main()
