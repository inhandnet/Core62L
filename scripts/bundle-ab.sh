#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
umask 077
: "${PACKAGE:?}" "${ROOT_IMAGE:?}" "${KEYS:?}" "${VER:?}"
# Enforce the same profile checks when this helper is invoked on its own.
python3 -IB "$(dirname "$0")/sdk-security.py" check --keys "$KEYS"
rauc=${RAUC:-rauc}
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
mkdir "$work/content"
cp --reflink=auto "$ROOT_IMAGE/rootfs.img" "$work/content/rootfs.img"
cp "$PACKAGE/fitImage" "$work/content/boot.img"
cat > "$work/content/manifest.raucm" <<EOF
[update]
compatible=Core62L
version=$VER
build=$(date -u -d "@$SOURCE_DATE_EPOCH" +%Y%m%d%H%M%S)
[bundle]
format=verity
[image.rootfs]
filename=rootfs.img
adaptive=block-hash-index
[image.boot]
filename=boot.img
EOF
# Keep a stable loader across ordinary slot updates. A key change requires a
# separately reviewed loader upgrade with an explicitly versioned payload.
if [[ -n ${LOADER_VERSION:-} ]]; then
    [[ $LOADER_VERSION =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
    printf '%s\n' "$LOADER_VERSION" > "$work/LOADER_VERSION"
    cp "$SECURITY_DIR/etc/som/fit.sha256" "$work/FIT_SHA256"
    members=(LOADER_VERSION FIT_SHA256)
    if [[ -n ${FACTORY_RECORD:-} ]]; then
        cp "$FACTORY_RECORD" "$work/EFUSE.BIN"
        members+=(EFUSE.BIN)
    fi
    tar --owner=0 --group=0 --numeric-owner --mtime="@$SOURCE_DATE_EPOCH" \
        -cf "$work/content/loader.tar" -C "$PACKAGE/loader" tiboot3.bin tispl.bin u-boot.img -C "$work" "${members[@]}"
    cat > "$work/content/hook.sh" <<'EOF'
#!/bin/sh
case "$1" in
slot-install) exec /usr/lib/som-ota/loader-install ;;
*) exit 0 ;;
esac
EOF
    chmod 0755 "$work/content/hook.sh"
    cat >> "$work/content/manifest.raucm" <<'EOF'
[hooks]
filename=hook.sh
[image.loader]
filename=loader.tar
hooks=install
EOF
elif [[ -n ${FACTORY_RECORD:-} ]]; then
    echo 'A factory record requires a versioned loader' >&2
    exit 1
fi
"$rauc" bundle --cert="$KEYS/ota/signer.crt" --key="$KEYS/ota/signer.key" "$work/content" "$1"
"$rauc" info --keyring="$KEYS/ota/keyring.pem" "$1" >/dev/null
echo "PASS signed RAUC verity bundle"
