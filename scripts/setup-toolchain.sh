#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Install the pinned Arm GNU cross compiler into a new directory.
set -euo pipefail
umask 077

die() { printf 'setup-toolchain: %s\n' "$*" >&2; exit 1; }

if (( $# < 1 || $# > 2 )) || [[ $1 != /* ]]; then
    die 'usage: setup-toolchain.sh /absolute/new-directory [local-archive.tar.xz]'
fi
target=${1%/}
[[ -n $target && ! -e $target && ! -L $target ]] || die "target exists: $1"
name=arm-gnu-toolchain-15.2.rel1-x86_64-aarch64-none-linux-gnu
sha256=9a685b335bd709d683a8c782253c37e8c36c10e6924e59e39d4769b02132eb43
url="https://developer.arm.com/-/media/Files/downloads/gnu/15.2.rel1/binrel/$name.tar.xz"
gcc="$name/bin/aarch64-none-linux-gnu-gcc"

# Stage on the same filesystem and install only after all checks succeed.
parent=$(dirname -- "$target")
mkdir -p -- "$parent"
stage=$(mktemp -d -- "$parent/.arm-gnu.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
archive="$stage/compiler.tar.xz"
if (( $# == 2 )); then
    [[ -f $2 ]] || die 'local compiler archive is missing'
    cp -- "$2" "$archive"
else
    curl -q --fail --location --silent --show-error --proto '=https' \
        --proto-redir '=https' --retry 3 --connect-timeout 30 --max-time 900 \
        --output "$archive" "$url"
fi
(cd "$stage" && printf '%s  compiler.tar.xz\n' "$sha256" | sha256sum --check --status -) ||
    die 'compiler archive SHA-256 mismatch'
mkdir "$stage/install"
tar --no-same-owner -xJf "$archive" -C "$stage/install"
compiler="$stage/install/$gcc"
[[ -x $compiler && $("$compiler" -dumpmachine) == aarch64-none-linux-gnu ]] ||
    die 'unexpected compiler target'
[[ $("$compiler" -dumpfullversion) == 15.2.* ]] || die 'unexpected compiler version'
mv -T -n -- "$stage/install" "$target"
[[ ! -e $stage/install ]] || die "target appeared during installation: $target"
printf '%s\n' "$target/$gcc"
