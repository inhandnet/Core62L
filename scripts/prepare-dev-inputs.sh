#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Only public, vendor-supplied test fixtures. Never supply personal or production material.
set -euo pipefail
umask 077
dest=$(realpath -m "${1:?new output directory}")
[[ ! -e "$dest" && ! -L "$dest" ]]
mkdir -p "$dest"
fetch() {
    local name=$1 sum=$2 url=$3
    if [[ -n ${CORE62L_FIXTURE_CACHE:-} ]]; then
        cp -- "$CORE62L_FIXTURE_CACHE/$name" "$dest/$name"
    else
        curl -q --fail --silent --show-error --proto '=https' --retry 3 \
            --connect-timeout 20 --max-time 90 -o "$dest/$name" "$url"
    fi
    (cd "$dest" && printf '%s  %s\n' "$sum" "$name" | sha256sum -c --status -) ||
        { echo "Unexpected upstream test fixture: $name" >&2; exit 1; }
}
uboot=https://raw.githubusercontent.com/u-boot/u-boot/v2026.01/arch/arm/mach-k3/keys
fetch custMpk.key 195a8e888d4907459b65ba9821c9cad694b61e1cd7dc0fc8475729efcd6c2613 "$uboot/custMpk.key"
fetch custMpk.crt a8ae29d0845832350be3695db6df5bbfe54cae36aff543a09ddefcd97f701a67 "$uboot/custMpk.crt"
fetch default.pem ada6d2fd62ea342934ebc0fcefe133af320d1dea2d817e176ddac27c3abd11a2 \
    https://raw.githubusercontent.com/OP-TEE/optee_os/753afbbee1682f5d16fd30e87b31058a4fd4f4b8/keys/default.pem
