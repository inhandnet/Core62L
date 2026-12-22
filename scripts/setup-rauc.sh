#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Build the host RAUC used to create and check update bundles. Prints its path.
# usage: setup-rauc.sh NEW_DIRECTORY [rauc-1.13.tar.xz]
set -euo pipefail
umask 022
version=1.13
sha=1ddb218a5d713c8dbd6e04d5501d96629f1c8e2521576fbd9e7751edb7da113e
target=$(realpath -m "${1:?new directory}")
[[ ! -e $target ]] || { echo "already exists: $target" >&2; exit 1; }
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
archive=${2:-$work/rauc.tar.xz}
[[ -n ${2:-} ]] || curl -fsSL --retry 3 --proto '=https' -o "$archive" \
    "https://github.com/rauc/rauc/releases/download/v$version/rauc-$version.tar.xz"
echo "$sha  $archive" | sha256sum --check --quiet - >&2
tar --no-same-owner -xJf "$archive" -C "$work"
meson setup "$work/build" "$work/rauc-$version" --prefix "$target" --buildtype release \
    -Dservice=false -Dnetwork=false -Dstreaming=false -Djson=disabled -Dgpt=disabled -Dtests=false >&2
meson compile -C "$work/build" >&2
install -D -m755 "$work/build/rauc" "$target/bin/rauc"
"$target/bin/rauc" --version >&2
printf '%s\n' "$target/bin/rauc"
