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
cat > "$R/etc/rc.local" <<'EOF'
echo ENVSTAT-BEGIN
envstat
echo ENVSTAT-END
for c in /*.core; do
	[ -f "$c" ] || continue
	echo "CORE $c"
	n=$(basename "$c" .core)
	gdb -batch -ex bt -ex 'x/8i $pc-16' -ex 'info registers' \
	    -ex 'info sharedlibrary' "$(command -v "$n" || echo /usr/sbin/$n)" \
	    "$c" 2>&1
done
EOF
{
	sed -e 's/ size=[0-9]*//' -e 's/ sha256=[0-9a-f]*//' "$D/METALOG.sanitised"
	echo './kern type=dir uname=root gname=wheel mode=0755'
	echo './proc type=dir uname=root gname=wheel mode=0755'
	echo './netbsd type=file uname=root gname=wheel mode=0755'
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
