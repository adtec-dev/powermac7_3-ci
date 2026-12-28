# powermac7_3-ci

A QEMU machine that has the layout of a real Power Mac G5 (PowerMac7,3), the
OpenBIOS and NetBSD changes that go with it, and the CI that builds and tests
them.

This is for my own use, to compare NetBSD on QEMU with NetBSD on a real G5. It
is not meant for upstream QEMU: most of it was written with an AI, which QEMU
does not accept.

- `patches/qemu`: on QEMU 90f510207ed9b3dbef2ac81bd89fcbe0e8b07093
- `patches/openbios`: on OpenBIOS e5ac46d, apply with `git am --keep-cr`
- `patches/netbsd`: on zakinko/NetBSD-src 9f59715848f64b5507dbffe45e3bfc4cf608b5d5
- `tests/u3_i2c.py`: reads the sensors and the fan controller over the I2C
  controller, without a firmware or an OS
- `tests/u3_dart.py`: DMA from both buses through the IOMMU, in the same way
- `tests/k2_ata.py`: DMA of a disk on the ATA controller of K2, also through the
  IOMMU
- `tests/openbios.py`: looks at the device tree that OpenBIOS makes
- `scripts/mkdisk.sh`: makes a disk with the partition map of the real machine
- `scripts/boot.py`: boots NetBSD from that disk and looks for the temperatures
  and the fans in `envstat`

`build.yml` builds OpenBIOS and QEMU, `netbsd.yml` the NetBSD kernel and
userland, and `boot.yml` boots the last good builds of the two.

The patches are under the licences of the projects they change.
