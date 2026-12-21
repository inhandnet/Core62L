#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
U=$(realpath "${1:?U-Boot source}")
O=$(realpath -m "${2:?empty output directory}")
chip=${3:?AM62L31 or AM62L32}
case "$chip" in AM62L31|AM62L32) ;; *) exit 2;; esac
if [[ -e $O/.config ]]; then echo 'Use a fresh output directory.' >&2; exit 2; fi
export GIT_CEILING_DIRECTORIES="$(dirname "$U")" KBUILD_BUILD_USER=builder KBUILD_BUILD_HOST=local
export SOURCE_DATE_EPOCH=1767225600
build=(make -C "$U" O="$O" ARCH=arm CROSS_COMPILE="${CROSS_COMPILE:?cross compiler prefix}" -j"${JOBS:-6}")
"${build[@]}" am62lx_evm_defconfig
if [[ $chip = AM62L32 ]]; then
    "$U/scripts/config" --file "$O/.config" -e CORE62L_AM62L32
    "${build[@]}" olddefconfig
fi
"${build[@]}" u-boot.bin spl/u-boot-spl.bin
