#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Collect the checked images, changelogs and metadata of one release.
# usage: VER=Vx.y.z release-files.sh BUILD_DIR NEW_OUTPUT
set -euo pipefail
: "${VER:?}"
build=$(realpath -e "$1")
out=$2
images="$build/package/images"
[[ ! -e $out ]] || { echo "already exists: $out" >&2; exit 1; }
(cd "$images" && sha256sum --check --quiet SHA256SUMS)
python3 -B scripts/changelog.py --version "$VER" --output "$out"
cp "$images"/Core62L-SDFLASH-"$VER"-*.img.xz "$images/Core62L-$VER.raucb" "$out/"
# The installer already carries the compressed eMMC image.
burn=$(basename "$images"/Core62L-BURN-"$VER"-*.img)
mcopy -n -i "$build/package/installer.img@@1048576" "::$burn.xz" "$out/"
xz -dc "$out/$burn.xz" | cmp - "$images/$burn"
cp "$build/root/rootfs.packages.tsv" "$out/Core62L-$VER-packages.tsv"
chmod 644 "$out"/*
python3 -B scripts/release.py assets --version "$VER" --folder "$out" \
    --raw-size "$(stat -c %s "$build/package/installer.img")"
(cd "$out" && sha256sum --check SHA256SUMS)
