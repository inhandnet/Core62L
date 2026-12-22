#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd "$(dirname "$0")/.."
src="$PWD/board-support/ti-linux-kernel-6.18.38+git-ti-rt"
out=$(realpath -m "${OUT:-$PWD/out}")/linux
export KBUILD_BUILD_USER=builder KBUILD_BUILD_HOST=local KBUILD_BUILD_VERSION=1
export KBUILD_BUILD_TIMESTAMP="$(date -u -d "@${SOURCE_DATE_EPOCH:-1767225600}" '+%a %b %d %T UTC %Y')"
export GIT_CEILING_DIRECTORIES="$PWD/board-support"
mkdir -p "$out"
build=(make -C "$src" O="$out" ARCH=arm64 CROSS_COMPILE="${CROSS_COMPILE:?set CROSS_COMPILE}" LOCALVERSION=-core62l -j"${JOBS:-4}")
for goal in defconfig ti_arm64_prune.config ti_rt.config; do "${build[@]}" "$goal"; done
"$src/scripts/kconfig/merge_config.sh" -m -O "$out" "$out/.config" "$PWD/configs/hardware.config" "$PWD/configs/runtime.config"
"${build[@]}" olddefconfig
while IFS= read -r setting; do
    grep -Fxq "$setting" "$out/.config" || { echo "Missing kernel setting: $setting" >&2; exit 1; }
done < <(grep -hE '^(CONFIG_[A-Z0-9_]+=|# CONFIG_[A-Z0-9_]+ is not set$)' configs/{hardware,runtime}.config)
grep -Fx CONFIG_PREEMPT_RT=y "$out/.config"
grep -Fx CONFIG_GPIO_WATCHDOG=y "$out/.config"
"${build[@]}" ti/k3-am62l3-evm.dtb ti/k3-am62l3-core62l.dtb
if [[ ${1:-full} == dtb ]]; then exit 0; fi
"${build[@]}" Image modules
test -s "$out/arch/arm64/boot/Image"
test -s "$out/modules.order"
