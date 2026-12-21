#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd "$(dirname "$0")/.."
src="$PWD/board-support/trusted-firmware-a-2.15+git"
out=$(realpath -m "${OUT:-$PWD/out}")
export SOURCE_DATE_EPOCH=1767225600
hdr=core62l_ddr4_1gb_800.h
size=0x40000000ULL
path="$src/plat/ti/k3low/common/drivers/k3-ddrss/$hdr"
dtsi="${path%.h}.dtsi"
[[ $(sha256sum < "$dtsi" | cut -d' ' -f1) == 4ce3c66783955410990d6d99ef1f3d7cc8787490e68a0bed1ad4f515a3ce0e03 ]] ||
    { echo 'Unexpected 1 GiB DDR4 configuration.' >&2; exit 1; }
digest=$(cat "$path" "$dtsi" | sha256sum | cut -d' ' -f1)
# A different DDR setup gets a separate object tree, even for incremental builds.
obj="$out/tfa/$size-$digest"
mkdir -p "$obj" "$out/boot"
make -C "$src" -j"${JOBS:-4}" ARCH=aarch64 CROSS_COMPILE="${CROSS_COMPILE:?set CROSS_COMPILE}" \
  BUILD_BASE="$obj" PLAT=k3low K3_PM_SYSTEM_SUSPEND=1 TARGET_BOARD=am62lx SPD=opteed \
  DDR_CFG_HEADER="$hdr" AM62L_DDR_RAM_SIZE="$size" BUILD_STRING=12.01.00.05
for file in bl1.bin bl31.bin; do
  bin="$obj/k3low/am62lx/release/$file"
  test -s "$bin"
  install -m 0644 "$bin" "$out/boot/$file"
done
printf '%s %s %s\n' "$hdr" "$size" "$digest" > "$out/boot/.ddr-config"
