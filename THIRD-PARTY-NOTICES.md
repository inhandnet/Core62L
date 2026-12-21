# Components and licensing

The root [Apache-2.0 license](LICENSE) covers original project scripts,
configuration and documentation unless marked otherwise. Each upstream component
retains its own terms, copyright notices and file-specific exceptions.

| Source under board-support | License entry point |
| --- | --- |
| ti-linux-kernel-6.18.38+git-ti-rt | COPYING and LICENSES/, including the syscall exception |
| ti-u-boot-2026.01+git | Licenses/ and individual SPDX notices |
| trusted-firmware-a-2.15+git | license.rst and component-specific notices |
| optee-os-4.10.0+git | LICENSE and component-specific notices |

The baseline is TI Processor SDK Linux AM62LX 12.01.00.05. The board changes
reuse the EVM entry points. Upstream development credentials and test fixtures
are unsuitable for deployment. Never use them to authenticate a release.
The external toolchain, firmware, Debian packages and binary images have
separate terms. Redistribution of each item requires its own provenance and
license review. A release must include the corresponding notices, software
inventory, and a verified route to corresponding sources.

## TI System Firmware 12.01.02

The two AM62LX ti-fs-firmware files under prebuilt-images/am62lxx-evm/ti-sysfw
are distributed unchanged, only for use with TI devices. See
[LICENSE.ti](LICENSES/LICENSE.ti) for all conditions, including the binary
distribution and reverse engineering restrictions. Include the complete
notice and license with any permitted binary distribution. See the upstream
[firmware inventory](https://github.com/TexasInstruments/ti-linux-firmware/blob/9dffeff8264765a462d6f96b50ba12e4ad7fba70/WHENCE#L6133-L6137).

## OP-TEE and vendor comparison material

This build compiles OP-TEE from source. The original SDK BL32 is reference
material only. Its bytes are distinct from the development build. For an
OP-TEE binary distribution include the complete Linaro notice in
[LICENSE](board-support/optee-os-4.10.0+git/LICENSE) and all other applicable
notices. See the [TI RT SDK software inventory](https://www.ti.com/tool/download/AM62L-LINUX-RT-SDK/12.01.00.05.03)
for the original distribution. The two TI system firmware files and OP-TEE
use separate licenses.
