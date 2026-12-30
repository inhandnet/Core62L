# Vendor baseline and board-specific changes

The Core62L development target uses TI Processor SDK Linux RT for AM62LX.
The [12.01.00.05.03 distribution](https://www.ti.com/tool/download/AM62L-LINUX-RT-SDK/12.01.00.05.03)
provides a [software inventory](https://dr-download.ti.com/software-development/software-development-kit-sdk/MD-pksc0x1Akk/12.01.00.05.03/sbom-am62lxx-evm-rt-12.01.00.05.03.zip).
Its SHA-256 is `00e0fe79cfc868479f903211d0f694ca7afeef3b9855d3ad2eeb505677cb5a35`.
The three SDK reference files match the inventory. Only the two TI system firmware inputs are redistributed. The prebuilt BL32, unrelated vendor test keys, and mbedTLS test suites are omitted. The build fetches digest-pinned U-Boot and OP-TEE public development fixtures outside the source tree. The board-specific
source adaptations below are separate from that comparison.

| Component | Changes relative to the vendor baseline |
| --- | --- |
| TI Linux RT 6.18.38 | One existing k3-am62l3-evm.dts for the carrier and module. Keep kernel fragments outside the vendor tree. |
| TI U-Boot 2026.01 | Reuse the existing EVM DTS, U-Boot DTSI, defconfig, board Kconfig and environment. Restrict early peripherals and programming commands. The main U-Boot reads the module identity and passes it to Linux in the device tree. |
| TF-A 2.15 | One power-management change and a 1 GiB DDR4 SysConfig table with its TF-A wrapper. |
| OP-TEE 4.10.0 | Disable the K3 OTP programming PTA for AM62LX in plat-k3/conf.mk. Limit DDR registration to the 1 GiB board when CFG_CORE62L_DDR_SIZE is set. Use the source-built tee-pager_v2.bin for development. |
| TI system firmware 12.01.02 | Preserve the two original files. Verify both against pinned SHA-256 values before assembly. |

The optional k3conf utility is outside the component build. Its version and
license must be checked separately before any root filesystem inclusion.
The source-built OP-TEE component has not been demonstrated equivalent to
the original prebuilt BL32. See [notices](THIRD-PARTY-NOTICES.md).

## OP-TEE device keys

[build-optee.sh](scripts/build-optee.sh) embeds the PKCS#11 trusted application
in BL32 and disables loading additional TAs from Linux or secure storage. The
core and the PKCS#11 TA each have a 256 KiB heap. The local OP-TEE changes
cover EC and RSA key import, signing, handling of unavailable token objects
and storage errors. A missing or unreadable index with existing objects must
not trigger automatic initialization of an empty store.

The eMMC A/B root filesystem includes the OP-TEE client, OpenSC, a
[patched OpenSSL provider](filesystem/pkcs11-provider) and `tee-key`.
The Linux service `tee-supplicant` requires a mounted `/persist` and stores
device-bound encrypted objects in `/persist/tee` using the REE filesystem.
This configuration does not provide RPMB rollback protection. Formatting
`/userdata` preserves the objects. Replacing or erasing `/persist` can lose
them. The standalone SD development image lacks this A/B user-space setup.

## Memory and storage

For this AM62L31 board BL1 initializes DDR before the device tree is used.
The TF-A wrapper core62l_ddr4_1gb_800.h includes the register definitions
from core62l_ddr4_1gb_800.dtsi. The extra PLL frequency macro satisfies the
TI driver. Replacing either file invalidates the TF-A build directory.
Use the approved 1 GiB DDR4, single-rank x16, 800 MHz input for this assembly.
Do not substitute a 512 MiB or an LPDDR4 loader. U-Boot, SPL, OP-TEE and
Linux use a single 1 GiB bank starting at 0x80000000.

The fitted eMMC is nominally 8 GB. MMC0 uses an eight-bit bus and the MMC
driver detects capacity at runtime. The SD image layout is independent of
eMMC capacity. Automatic growth is restricted to a dedicated SD card.
