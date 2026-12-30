#!/bin/bash
# Build pkcs11-tee.so, the OpenSSL provider for keys in OP-TEE: pkcs11-provider 1.0-3 of
# Debian 13 with keep-public-keys-out.patch. Needs docker and a Debian mirror. Only needed
# to change it, the result is part of the root file system overlay.
# usage: build.sh OUTPUT_FILE
set -euo pipefail
[[ $# = 1 ]] || { sed -n 5p "$0" | cut -c3-; exit 2; }
here=$(cd "$(dirname "$0")" && pwd) out=$(realpath -m "$1") work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp "$here/keep-public-keys-out.patch" "$work/"
docker run --rm -v "$work:/w" -w /w -e MIRROR="${DEBIAN_MIRROR:-http://deb.debian.org}" -e OWNER="$(id -u):$(id -g)" debian:trixie bash -euc '
  sed -i "s#http://deb.debian.org#$MIRROR#; s/^Types: deb\$/Types: deb deb-src/" /etc/apt/sources.list.d/*.sources
  dpkg --add-architecture arm64; apt-get update -qq
  apt-get install -y -qq --no-install-recommends crossbuild-essential-arm64 dpkg-dev meson ninja-build pkgconf libssl-dev:arm64 > /dev/null 2>&1
  apt-get source -qq pkcs11-provider=1.0-3 > /dev/null 2>&1
  patch -d pkcs11-provider-1.0 -p1 < keep-public-keys-out.patch
  printf "[binaries]\nc = \"aarch64-linux-gnu-gcc\"\nstrip = \"aarch64-linux-gnu-strip\"\npkg-config = \"pkg-config\"\n[host_machine]\nsystem = \"linux\"\ncpu_family = \"aarch64\"\ncpu = \"aarch64\"\nendian = \"little\"\n" | tr "\"" "\047" > cross
  export PKG_CONFIG_LIBDIR=/usr/lib/aarch64-linux-gnu/pkgconfig DEB_BUILD_MAINT_OPTIONS=hardening=+all SOURCE_DATE_EPOCH=0
  eval "$(dpkg-architecture -aarm64 -f -c dpkg-buildflags --export=sh 2> /dev/null)"
  cd pkcs11-provider-1.0; meson setup ../b . --cross-file ../cross --buildtype=plain > /dev/null
  ninja -C ../b src/pkcs11.so > /dev/null; aarch64-linux-gnu-strip --strip-unneeded -o ../pkcs11-tee.so ../b/src/pkcs11.so
  chown -R "$OWNER" /w'
install -m 644 "$work/pkcs11-tee.so" "$out"
sha256sum "$out"
