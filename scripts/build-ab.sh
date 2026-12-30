#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Build offline. Inputs and output directories are supplied explicitly.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
BASE=${BASE:-filesystem/debian/debian13-arm64-base.tar.zst}
: "${OUT:?new component directory}" "${VER:?version}"
mode=${1:-full}
[[ $mode == full || $mode == images ]] || { echo "usage: $0 [full|images]" >&2; exit 2; }
OUT=$(realpath -m "$OUT")
BASE=$(realpath -e "$BASE")
if head -c 40 "$BASE" | grep -aq "^version https://git-lfs"; then
    echo "Run git lfs pull to download the base archive" >&2
    exit 1
fi
# SDK versions and numbered development builds default to the public TI key.
# Provisioning always needs explicit private credentials.
# An explicitly supplied (including empty) directory never falls back.
if [[ ! -v KEYS ]]; then
    [[ $VER =~ ^V[0-9]+\.[0-9]+\.[0-9]+(-dev[0-9]+)?$ && -z ${FACTORY_RECORD:-} ]] ||
        { echo "Set external KEYS for provisioning or custom version suffixes" >&2; exit 2; }
    KEYS="${XDG_CACHE_HOME:-$HOME/.cache}/core62l/ti-dev"
    if [[ ! -e $KEYS && ! -L $KEYS ]]; then
        python3 -IB scripts/sdk-security.py init-dev --keys "$KEYS"
    fi
    [[ -f "$KEYS/TI-DEVELOPMENT" ]] || { echo "Invalid default development directory" >&2; exit 1; }
fi
KEYS=$(realpath -e "${KEYS:?external key directory}")
export OUT BASE KEYS POLICY
POLICY=$(realpath -e "${POLICY:-configs/security.toml}")
export SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-$(date +%s)}
export JOBS=${JOBS:-4} RAUC=${RAUC:-rauc} VER
export LOADER_VERSION=${LOADER_VERSION:-1.0.14}
[[ $VER =~ ^V[0-9]+\.[0-9]+\.[0-9]+(-[a-zA-Z0-9.]+)?$ && $JOBS =~ ^[1-9][0-9]*$ ]]
[[ $SOURCE_DATE_EPOCH =~ ^[0-9]+$ && $LOADER_VERSION =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
[[ "$KEYS/" != "$OUT/"* && "$OUT/" != "$KEYS/"* && "$OUT/" != "$PWD/board-support/"* ]]
[[ ! "$PWD$OUT$KEYS$BASE" =~ [[:space:]] ]]
if [[ -n ${BUILD_DIR:-} ]]; then
    BUILD_DIR=$(realpath -m "$BUILD_DIR")
    [[ "$BUILD_DIR/" != "$KEYS/"* && "$KEYS/" != "$BUILD_DIR/"* ]]
fi
"$RAUC" --version
python3 -IB scripts/sdk-security.py check --keys "$KEYS"
echo "$(cat filesystem/debian/base.sha256)  $BASE" | sha256sum --check -
export SOM_PROVISION
SOM_PROVISION=$(python3 -IB -c 'import sys,tomllib; print(int(tomllib.load(open(sys.argv[1],"rb"))["provision"]["enabled"]))' "$POLICY")
[[ -z ${FACTORY_RECORD:-} || $SOM_PROVISION == 1 ]] || { echo 'Provisioning disabled' >&2; exit 1; }
if [[ $SOM_PROVISION == 1 && -e $KEYS/TEST-ONLY ]]; then
    echo "Test credentials cannot enable provisioning" >&2
    exit 1
fi
if [[ $mode == full ]]; then
    : "${CROSS_COMPILE:?Arm GNU toolchain prefix}"
    mkdir -m700 "$OUT"
    python3 -IB layout/gen.py
    bash scripts/build-atf.sh
    bash scripts/build-ab-uboot.sh
    SOM_TA_PUBLIC="$KEYS/optee/ta-public.pem" bash scripts/build-optee.sh
    bash scripts/build-linux.sh
    bash scripts/stage-modules.sh "$OUT/linux" "$OUT/modules"
else
    [[ -d $OUT && -n ${BUILD_DIR:-} ]] || { echo 'images requires existing OUT and fresh BUILD_DIR' >&2; exit 2; }
fi
if [[ "$SOM_PROVISION" == 1 ]]; then
    grep -qx CONFIG_SOM_PROVISION=y "$OUT/uboot/.config"
else
    if grep -Eq '^CONFIG_(SOM_PROVISION|CMD_FUSE|K3_FUSE)=y' "$OUT/uboot/.config"; then
        echo "Production provisioning code is enabled in a standard build" >&2
        exit 1
    fi
fi
python3 -IB scripts/check-linux.py "$OUT/linux/arch/arm64/boot/dts/ti/k3-am62l3-evm.dtb" AM62L31
python3 -IB scripts/check-linux.py "$OUT/linux/arch/arm64/boot/dts/ti/k3-am62l3-core62l.dtb" AM62L31 --installer
python3 -IB scripts/test-ab.py
build=$(realpath -m "${BUILD_DIR:-$OUT/build}")
mkdir -m700 "$build"
export PACKAGE="$build/package" ROOT_IMAGE="$build/root" SECURITY_DIR="$build/security"
export GEN_INIT_CPIO="$OUT/linux/usr/gen_init_cpio"
python3 -IB scripts/sdk-security.py render --keys "$KEYS" --policy "$POLICY" --output "$SECURITY_DIR"
sudo bash scripts/build-ab-rootfs.sh "$BASE" "$OUT/modules" "$ROOT_IMAGE" "$VER" "$SOURCE_DATE_EPOCH"
bash filesystem/initramfs/build.sh "$BASE" "$ROOT_IMAGE/rootfs.verity" "$SECURITY_DIR" "$ROOT_IMAGE/initramfs.cpio.lz4"
bash scripts/pack-ab.sh
bash scripts/check-ab-images.sh
printf 'Offline checks passed. Board validation pending. Files in %s/images\n' "$PACKAGE"
