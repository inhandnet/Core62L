#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Build into a fresh directory. Treat only the listed files as build results.
set -euo pipefail
cd "$(dirname "$0")/.."
OUT=$(realpath -m "${OUT:-$PWD/out/bsp}")
export OUT
: "${CROSS_COMPILE:?set the Arm cross compiler prefix}"
if [[ "$PWD$OUT$CROSS_COMPILE" =~ [[:space:]] ]]; then
    echo "TI Make requires paths without whitespace (source, output and toolchain)." >&2
    exit 2
fi
[[ ! -e "$OUT" ]] || { echo 'Select a new OUT directory' >&2; exit 2; }
mkdir -p "$OUT"
src="$PWD/board-support/ti-u-boot-2026.01+git"
bash scripts/prepare-dev-inputs.sh "$OUT/fixtures"
bash scripts/build-atf.sh
bash scripts/build-uboot.sh "$src" "$OUT/uboot" AM62L31
bash scripts/build-optee.sh
bash scripts/build-boot.sh
bash scripts/build-linux.sh
bash scripts/check-components.sh "$OUT"
