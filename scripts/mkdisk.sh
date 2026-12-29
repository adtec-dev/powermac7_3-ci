#!/bin/sh
# mkdisk.sh destdir tooldir srcdir kernel ofwboot.xcf out.img
#
# Lay a disk out as on the real G5: an Apple partition map, an HFS partition
# with ofwboot, and the root.  The hole up to the end of the root is sparse.
set -e
D=$1 T=$2 SRC=$3 K=$4 BOOT=$5 OUT=$6
HERE=$(cd "$(dirname "$0")" && pwd)
X=$(mktemp -d)
trap 'rm -rf "$X"' 0

cp -a "$D" "$X/root"
R=$X/root
mkdir -p "$R/kern" "$R/proc"
cp "$K" "$R/netbsd"
for f in jmp t_setjmp t_sigstack t_threadjmp; do
	cp "$SRC/$f" "$R/$f"
done
cat > "$R/etc/fstab" <<'EOF'
ROOT.a		/		ffs	rw	1 1
kernfs		/kern		kernfs	rw
ptyfs		/dev/pts	ptyfs	rw
procfs		/proc		procfs	rw
EOF
cat >> "$R/etc/rc.conf" <<'EOF'
rc_configured=YES
hostname=g5
postfix=NO
makemandb=NO
EOF
# the console is a serial line, and its getty is off by default
sed '/^console/s/off secure/on secure/' "$D/etc/ttys" > "$R/etc/ttys"
grep -q '^console.*on secure' "$R/etc/ttys"
cat > "$R/etc/rc.local" <<'EOF'
echo ENVSTAT-BEGIN
envstat
echo ENVSTAT-END
for t in t_setjmp t_sigstack t_threadjmp; do
	echo "== $t"
	/$t
done
/jmp
for c in secp224r1 prime256v1 secp384r1 secp521r1 secp256k1; do
	openssl ecparam -name $c -genkey -noout -out /var/tmp/k.pem
	openssl ec -in /var/tmp/k.pem -check -noout 2>&1 |
	    grep -q 'EC Key valid' && echo "CURVE ok $c" || echo "CURVE bad $c"
done
for c in /*.core; do
	[ -f "$c" ] || continue
	# there is no debugger in the image: the kernel says where it was
	# and the trace says what was mapped there
	n=$(basename "$c" .core)
	echo "CORE $n"
	sysctl -w machdep.printfataltraps=1
	ktrace -i -f /var/tmp/kt "$n"
	kdump -f /var/tmp/kt | grep -E 'NAMI|mmap|PSIG|SIG' | tail -120
done
EOF
[ -n "$REAL" ] || cat >> "$R/etc/rc.local" <<'EOF'
# past the caches, over the HFS partition behind its only file
f=/var/tmp/random
dd if=/dev/urandom of=$f bs=64k count=512 2>/dev/null
dd if=$f of=/dev/rwd0c bs=64k seek=1000
want=$(openssl sha1 < $f)
for i in 1 2 3; do
	got=$(dd if=/dev/rwd0c bs=64k skip=1000 count=512 2>/dev/null |
	    openssl sha1)
	[ "$got" = "$want" ] && echo "DMA ok" || echo "DMA bad $got $want"
done
# QEMU answers for the gateway
lan() {
	# the address is of use when nobody else turns out to have it
	ifconfig -w 20
	ping -o -c 10 -w 15 10.0.2.2 > /var/tmp/ping 2>&1 && echo "LAN ok" || {
		echo "LAN bad"
		cat /var/tmp/ping
		ifconfig gem0
		netstat -in
		vmstat -i
	}
}
ifconfig gem0 inet 10.0.2.15 netmask 255.255.255.0 up
lan
for i in 11 12 13 14 15 11 12 13 14 15; do
	sysctl -w machdep.sleep=$i && echo "STAGE ok $i" || echo "STAGE bad $i"
done
# every device stops and starts again
for i in 1 2 3; do
	sysctl -w machdep.sleep=1 && echo "SLEEP ok" || echo "SLEEP bad"
	got=$(dd if=/dev/rwd0c bs=64k skip=1000 count=512 2>/dev/null |
	    openssl sha1)
	[ "$got" = "$want" ] && echo "WAKE ok" || echo "WAKE bad $got $want"
	lan
done
envstat | grep -q 'degC' && echo "WAKE ok" || echo "WAKE bad sensors"
# and the power goes, but for the memory; boot.py wakes the machine up
for i in 1 2; do
	sysctl -w machdep.sleep=3 && echo "NAP ok" || echo "NAP bad"
	got=$(dd if=/dev/rwd0c bs=64k skip=1000 count=512 2>/dev/null |
	    openssl sha1)
	[ "$got" = "$want" ] && echo "NAP disk ok" || echo "NAP disk bad $got"
	lan
done
rm $f
EOF
[ -z "$REAL" ] || {
	# for the real machine: reach it over the network, keep the logs, and
	# go back to the firmware after 20 minutes unless there is a /stay
	cat >> "$R/etc/rc.conf" <<'EOF'
dhcpcd=YES
sshd=YES
powerd=YES
EOF
	sed 's/^duid$/clientid/' "$D/etc/dhcpcd.conf" > "$R/etc/dhcpcd.conf"
	{
		echo 'PermitRootLogin prohibit-password'
		cat "$D/etc/ssh/sshd_config"
	} > "$R/etc/ssh/sshd_config"
	mkdir -p "$R/root/.ssh"
	# room for a key, which is written over this line in the image
	printf '#G5KEY%01017d\n' 0 > "$R/root/.ssh/authorized_keys"
	mv "$R/etc/rc.local" "$R/etc/rc.tests"
	cat > "$R/etc/rc.local" <<'EOF'
dmesg > /var/log/dmesg.first
ifconfig -a > /var/log/ifconfig.first
sync
sh /etc/rc.tests 2>&1 | tee /var/log/tests.log
sync
(
	n=0
	while [ $n -lt 120 ]; do
		{ date; envstat; } >> /var/log/envstat.log 2>&1
		sync
		sleep 10
		n=$((n + 1))
	done
	[ -e /stay ] || shutdown -r now
) &
EOF
}
{
	sed -e 's/ size=[0-9]*//' -e 's/ sha256=[0-9a-f]*//' "$D/METALOG.sanitised"
	echo './kern type=dir uname=root gname=wheel mode=0755'
	echo './proc type=dir uname=root gname=wheel mode=0755'
	echo './netbsd type=file uname=root gname=wheel mode=0755'
	for f in jmp t_setjmp t_sigstack t_threadjmp; do
		echo "./$f type=file uname=root gname=wheel mode=0755"
	done
	[ -z "$REAL" ] || {
		echo './etc/rc.tests type=file uname=root gname=wheel mode=0644'
		echo './root/.ssh type=dir uname=root gname=wheel mode=0700'
		echo './root/.ssh/authorized_keys type=file uname=root gname=wheel mode=0600'
	}
	(cd "$D" && TOOL_MKNOD=$T/bin/nbmknod sh dev/MAKEDEV -s all) |
	    sed -e 's|^\.|./dev|'
} > "$X/spec"
"$T/bin/nbmakefs" -t ffs -B be -o version=2 -s 1500m -F "$X/spec" \
    -N "$SRC/etc" "$X/root.img" "$R" > "$X/makefs.log" 2>&1 ||
    { tail -20 "$X/makefs.log"; exit 1; }

truncate -s $((262144 * 512)) "$X/hfs.img"
hformat -l NetBSDboot "$X/hfs.img" > /dev/null
hcopy -r "$BOOT" :ofwboot.xcf
hdir
humount

rm -f "$OUT"
python3 "$HERE/apm.py" "$OUT"
dd if="$X/hfs.img" of="$OUT" bs=512 seek=64 conv=notrunc,sparse status=none
dd if="$X/root.img" of="$OUT" bs=512 seek=262208 conv=notrunc,sparse status=none
ls -ls "$OUT"
[ -z "$REAL" ] || gzip -1 -c "$X/root.img" > "$REAL"
