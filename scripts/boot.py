#!/usr/bin/env python3
"""boot.py qemu bios datadir disk [seconds]

Boot NetBSD on powermac7_3 up to the login prompt and check that it found the
temperature sensors and the fans.
"""
import os
import pty
import re
import select
import signal
import sys
import time

STEPS = [
    (r'0 > $', 'boot hd:2,\\ofwboot.xcf\r'),
    (r'root device[^\n]*: $', 'wd0a\r'),
    (r'dump device[^\n]*: $', '\r'),
    (r'file system[^\n]*: $', '\r'),
    (r'init path[^\n]*: $', '\r'),
]
# rc prints "ddb.onpanic: 1 -> 0"
PANIC = r'(?<!on)panic: |\ndb(\{\d+\})?> '
END = r'login: |Enter pathname of shell|' + PANIC


def boot(args, limit):
    pid, fd = pty.fork()
    if pid == 0:
        os.execv(args[0], args)
    buf = ''
    pos = 0
    start = time.time()
    while time.time() - start < limit:
        if select.select([fd], [], [], 0.5)[0]:
            try:
                data = os.read(fd, 65536)
            except OSError:
                break
            if not data:
                break
            # may leave nothing, which is not the end
            data = data.decode('latin1').replace('\r', '')
            sys.stdout.write(data)
            sys.stdout.flush()
            buf += data
        for prompt, answer in STEPS:
            if re.search(prompt, buf[pos:]):
                pos = len(buf)
                time.sleep(0.3)
                # the firmware loses characters that arrive too fast
                for c in answer:
                    os.write(fd, c.encode())
                    time.sleep(0.15)
                break
        if re.search(END, buf):
            # the message and the trace of a panic come after the word
            limit = min(limit, time.time() - start + 8)
    done, status = os.waitpid(pid, os.WNOHANG)
    if done:
        print('\n== QEMU went away by itself, wait status 0x%x' % status)
        if 'GITHUB_OUTPUT' in os.environ:
            with open(os.environ['GITHUB_OUTPUT'], 'a') as f:
                f.write('qemu-died=yes\n')
    else:
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)
    print('\n== stopped after %d s' % (time.time() - start))
    return buf


def main():
    qemu, bios, data, disk = sys.argv[1:5]
    mem = os.environ.get('G5_MEM', '512')
    limit = int(sys.argv[5]) if len(sys.argv) > 5 else 600
    buf = boot([os.path.abspath(qemu), '-L', data, '-bios', bios,
                '-M', 'powermac7_3', '-m', mem, '-nographic', '-snapshot',
                '-nic', 'none', '-prom-env', 'auto-boot?=false',
                '-drive', 'file=%s,format=raw,if=ide' % disk], limit)
    env = re.search(r'ENVSTAT-BEGIN\n(.*?)ENVSTAT-END', buf, re.S)
    env = env.group(1) if env else ''
    total = re.search(r'total memory = (\d+) MB', buf)
    checks = [
        ('reached the login prompt', 'login: ' in buf),
        ('no panic', not re.search(PANIC, buf)),
        ('a temperature', re.search(r'\d+\.\d+.*degC', env)),
        ('a fan', re.search(r'\d+.*RPM', env)),
        ('setjmp', 'JMP-END good' in buf),
        ("NetBSD's own setjmp tests", buf.count('ATF end good') == 3),
        ('disk DMA', buf.count('DMA ok') == 3),
        ('devices stop and start',
         buf.count('SLEEP ok') == 3 and buf.count('WAKE ok') == 4),
        ('all of the memory', total and int(total.group(1)) == int(mem)),
        ('elliptic curves', buf.count('CURVE ok') == 5),
        ('the CPUs agree on the time',
         'went backwards' not in buf and 'gone backwards' not in buf),
        ('nothing dumped core', 'core dumped' not in buf),
    ]
    for name, ok in checks:
        print('%-4s %s' % ('ok' if ok else 'FAIL', name))
    return 0 if all(ok for _, ok in checks) else 1


if __name__ == '__main__':
    sys.exit(main())
