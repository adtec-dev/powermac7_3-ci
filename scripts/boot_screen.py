#!/usr/bin/env python3
"""boot_screen.py qemu bios datadir disk outdir [seconds]

Boot NetBSD on powermac7_3 with the screen and the USB keyboard as console.
Nothing reads the screen here: the pictures go to outdir, and a prompt is
where it has not changed for a while.
"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tests"))
from screen import png     # noqa: E402

KEYS = {" ": "spc", "\n": "ret", "/": "slash", "-": "minus", ".": "dot"}
# There is a getty on the console and one on ttyE0, for the one keyboard, so
# that what comes after the login can go to either
ANSWERS = ["root\n"]
QUIET = 25


class Monitor:
    def __init__(self, sock, tmp):
        self.f = sock.makefile("rw")
        self.tmp = tmp
        self.asleep = False
        self.f.readline()
        self.cmd("qmp_capabilities")

    def cmd(self, name, **args):
        self.f.write(json.dumps({"execute": name, "arguments": args}) + "\n")
        self.f.flush()
        while True:
            line = self.f.readline()
            if not line:
                sys.exit("QEMU went away at " + name)
            reply = json.loads(line)
            if "event" not in reply:
                return reply
            if reply["event"] == "SUSPEND":
                self.asleep = True

    def type(self, text):
        for c in text:
            self.cmd("send-key", keys=[{"type": "qcode",
                                        "data": KEYS.get(c, c)}])
            time.sleep(0.3)

    def screen(self):
        path = os.path.join(self.tmp, "s.ppm")
        self.cmd("screendump", filename=path)
        with open(path, "rb") as f:
            f.readline()
            w, h = map(int, f.readline().split())
            f.readline()
            return w, h, f.read()


def main():
    qemu, bios, data, disk, out = sys.argv[1:6]
    limit = int(sys.argv[6]) if len(sys.argv) > 6 else 600
    os.makedirs(out, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        srv = socket.socket(socket.AF_UNIX)
        srv.bind(tmp + "/m")
        srv.listen(1)
        p = subprocess.Popen(
            [qemu, "-L", data, "-bios", bios, "-M", "powermac7_3",
             "-m", "512", "-display", "none", "-snapshot",
             "-nic", "user,model=sungem",
             "-serial", "file:%s/serial.txt" % out,
             "-trace", "rv360_mode", "-D", "%s/trace.txt" % out,
             "-prom-env", "auto-boot?=true",
             "-prom-env", "boot-device=hd:2,\\ofwboot.xcf",
             "-drive", "file=%s,format=raw,if=ide" % disk,
             "-qmp", "unix:%s/m" % tmp])
        mon = Monitor(srv.accept()[0], tmp)
        answers = list(ANSWERS)
        start = changed = saved = time.time()
        last, n = None, 0
        while time.time() - start < limit and p.poll() is None:
            time.sleep(2)
            if mon.asleep:
                mon.asleep = False
                mon.cmd("system_wakeup")
                print("%4d s: woken up" % (time.time() - start))
                continue
            now, shot = time.time(), mon.screen()
            if shot != last:
                if last is None or shot[:2] != last[:2] or now - saved > 20:
                    png("%s/%03d-%04ds.png" % (out, n, now - start), *shot)
                    n, saved = n + 1, now
                last, changed = shot, now
            elif now - changed > QUIET and now - start > 60:
                png("%s/%03d-%04ds-quiet.png" % (out, n, now - start), *shot)
                n += 1
                if not answers:
                    break
                mon.type(answers[0])
                time.sleep(2)
                echo = mon.screen() != shot
                print("%4d s: typed %r, %s" % (now - start, answers[0],
                      "echoed" if echo else "no echo"))
                if echo:
                    answers.pop(0)
                changed = time.time()
        print("stopped after %d s, QEMU: %s" % (time.time() - start, p.poll()))
        print("size of the screen:", last and last[:2])
        p.kill()
        if answers:
            sys.exit("the login prompt did not take what was typed")


if __name__ == "__main__":
    main()
