#!/usr/bin/env python3
"""screen.py qemu openbios-ppc pc-bios prefix [WxHxD ...]

Send the output of OpenBIOS to the Radeon, let it scroll, and look at what is
on the screen.
"""
import json
import os
import re
import select
import socket
import struct
import subprocess
import sys
import tempfile
import time
import zlib

HEAD = "/pci@0,f0000000/ATY,WhelkParent@10/ATY,Whelk_A@0"
# with the sanitizers a line can take a third of a second
TIMEOUT = 480
# more than fit on the largest of the screens
LINES = 300


def png(path, w, h, rgb):
    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + \
            struct.pack(">I", zlib.crc32(body))
    rows = b"".join(b"\0" + rgb[y * w * 3:(y + 1) * w * 3] for y in range(h))
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" +
                chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
                chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))


class Machine:
    def __init__(self, qemu, bios, datadir, mode):
        self.dir = tempfile.TemporaryDirectory()
        path = os.path.join(self.dir.name, "m")
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(path)
        srv.listen(1)
        self.p = subprocess.Popen(
            [qemu, "-M", "powermac7_3", "-L", datadir, "-bios", bios,
             "-nographic", "-monitor", "none", "-serial", "stdio",
             "-nic", "none", "-prom-env", "auto-boot?=false", "-g", mode,
             "-qmp", "unix:" + path],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.mon = srv.accept()[0].makefile("rw")
        self.mon.readline()
        self.qmp("qmp_capabilities")

    def qmp(self, cmd, **args):
        self.mon.write(json.dumps({"execute": cmd, "arguments": args}) + "\n")
        self.mon.flush()
        while True:
            reply = json.loads(self.mon.readline())
            if "event" not in reply:
                assert "return" in reply, reply
                return

    def read(self, until, limit):
        out, end = b"", time.time() + limit
        while time.time() < end and not re.search(until, out):
            if select.select([self.p.stdout], [], [], 0.2)[0]:
                data = self.p.stdout.read1(65536)
                if not data:
                    break
                out += data.replace(b"\r", b"")
        return out.decode("latin1")

    def send(self, line):
        for c in line + "\r":
            self.p.stdin.write(c.encode())
            self.p.stdin.flush()
            time.sleep(0.02)

    def screen(self):
        path = os.path.join(self.dir.name, "s.ppm")
        self.qmp("screendump", filename=path)
        with open(path, "rb") as f:
            f.readline()
            w, h = map(int, f.readline().split())
            f.readline()
            return w, h, f.read()


def lit(shot):
    """The rows with something on them"""
    w, h, rgb = shot
    back = max(set(rgb[i:i + 3] for i in range(0, 300, 3)),
               key=lambda c: rgb.count(c))
    return [y for y in range(h)
            if rgb[y * w * 3:(y + 1) * w * 3] != back * w]


def run(qemu, bios, datadir, mode, out):
    w, h, _ = map(int, mode.split("x"))
    m = Machine(qemu, bios, datadir, mode)
    print(m.read(rb"\n\d+ > $", TIMEOUT))
    # back to the serial port when it is done, to know that it is
    m.send(': lines %x 0 do ." This is line " i . cr loop " scca" output ;' %
           LINES)
    m.read(rb"\d+ > $", 60)
    m.send('" %s" output' % HEAD)
    for _ in range(60):
        time.sleep(1)
        first = m.screen()
        if first[:2] == (w, h) and lit(first):
            break
    start = time.time()
    m.send("lines")
    back = re.search(r"\d+ > $", m.read(rb"\d+ > $", TIMEOUT))
    print("%d lines after %.1f s" % (LINES, time.time() - start))
    last = m.screen()
    m.p.kill()
    png(out, *last)
    rows = lit(last)
    ok = True
    for name, good in (("all lines are out", back is not None),
                       ("the mode is %dx%d" % (w, h),
                        first[:2] == (w, h) and last[:2] == (w, h)),
                       ("a prompt on the first one", 0 < len(lit(first)) < h),
                       ("text down to the bottom", len(rows) > h // 3 and
                        rows[-1] > h - 60)):
        print("%-4s %s: %s" % ("ok" if good else "FAIL", mode, name))
        ok &= good
    return ok


def main():
    qemu, bios, datadir, out = sys.argv[1:5]
    ok = True
    for mode in sys.argv[5:] or ["800x600x32"]:
        ok &= run(qemu, bios, datadir, mode, "%s-%s.png" % (out, mode))
    sys.exit(not ok)


if __name__ == "__main__":
    main()
