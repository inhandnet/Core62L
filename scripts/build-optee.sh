#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Development-only, source-built BL32. This does not reproduce the SDK prebuilt.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
src="$PWD/board-support/optee-os-4.10.0+git"
out=$(realpath -m "${OUT:-$PWD/out}")
obj="$out/optee"
boot="$out/boot"
prefix=${CROSS_COMPILE:?set the AArch64 cross compiler prefix}
jobs=${JOBS:-3}
[[ $jobs =~ ^[1-9][0-9]*$ && "$out/" != "$PWD/board-support/"* ]]
[[ ! -e $obj && ! -L $obj && ! -L $boot && ! -e $boot/bl32.bin && ! -L $boot/bl32.bin ]] ||
    { echo "Use a new OP-TEE output directory." >&2; exit 2; }

# A/B builds provide an external public key only. Keep the original pinned
# upstream fixture check for the independent SD development workflow.
if [[ -n ${SOM_TA_PUBLIC:-} ]]; then
    ta=$(realpath -e "$SOM_TA_PUBLIC")
    openssl rsa -in "$ta" -pubin -pubout 2>/dev/null | cmp - "$ta"
else
    ta="$out/fixtures/default.pem"
    [[ -f $ta && ! -L $ta &&
       $(git hash-object --no-filters "$ta") == 35b96a1d8965a15bf0152ae2e858055d7c23bbe9 ]] ||
        { echo "Missing or unexpected OP-TEE development fixture." >&2; exit 2; }
fi

# The PKCS#11 trusted application is embedded, so the boot chain verifies it. Linux
# cannot load or install any other trusted application (REE_FS_TA, SECSTOR_TA). The
# default heap of 32 KiB is full after about 17 keys and certificates.
pkcs11=fd02c9da-306c-48c7-a49c-bbd827ae86ee
mkdir -p "$obj" "$boot"
env -i PATH="$PATH" HOME="$obj" LANG=C TZ=UTC PYTHONDONTWRITEBYTECODE=1 \
    SOURCE_DATE_EPOCH=1767225600 GIT_CEILING_DIRECTORIES="$PWD/board-support" \
    make -C "$src" -j"$jobs" O="$obj" ARCH=arm PLATFORM=k3-am62lx \
    CFG_CORE62L_DDR_SIZE=0x40000000 \
    CROSS_COMPILE64="$prefix" CFG_ARM64_core=y CFG_USER_TA_TARGETS=ta_arm64 CFG_TEE_CORE_LOG_LEVEL=1 \
    TA_PUBLIC_KEY="$ta" TA_SIGN_KEY="$ta" \
    CFG_IN_TREE_EARLY_TAS="pkcs11/$pkcs11" CFG_PKCS11_TA_HEAP_SIZE=262144 \
    CFG_REE_FS_TA=n CFG_SECSTOR_TA=n CFG_WITH_STATS=n CFG_CORE_HEAP_SIZE=262144 \
    "$obj/core/tee-pager_v2.bin" "$obj/core/tee-pageable_v2.bin"

test -s "$obj/core/tee-pager_v2.bin"
[[ -f $obj/core/tee-pageable_v2.bin && ! -s $obj/core/tee-pageable_v2.bin ]]
for config in PLATFORM=k3 PLATFORM_FLAVOR=am62lx CFG_ARM64_core=y \
              CFG_USER_TA_TARGETS=ta_arm64 CFG_WITH_ARM_TRUSTED_FW=y CFG_WITH_PAGER=n CFG_TEE_CORE_LOG_LEVEL=1 \
              CFG_CORE62L_DDR_SIZE=0x40000000 CFG_TZDRAM_START=0x80200000 CFG_TZDRAM_SIZE=0x00400000 \
              CFG_EARLY_TA=y CFG_REE_FS_TA=n CFG_SECSTOR_TA=n CFG_SECSTOR_TA_MGMT_PTA=n CFG_WITH_STATS=n CFG_REE_FS=y CFG_RPMB_FS=n CFG_PKCS11_TA_HEAP_SIZE=262144 CFG_CORE_HEAP_SIZE=262144; do
    grep -Eq "^$config[[:space:]]*$" "$obj/conf.mk"
done
test -s "$obj/ta/pkcs11/$pkcs11.stripped.elf"
LC_ALL=C "${prefix}readelf" -h "$obj/core/tee.elf" > "$obj/elf-header.txt"
grep -Eq 'Machine:[[:space:]]+AArch64$' "$obj/elf-header.txt"
grep -Eq 'Entry point address:[[:space:]]+0x80200000$' "$obj/elf-header.txt"
if grep -Eq '^CFG_K3_OTP_KEYWRITING=y' "$obj/conf.mk" || [[ -e $obj/core/pta/k3/otp.o ]]; then
    echo "OTP programming must be absent." >&2
    exit 1
fi
install -m 0644 "$obj/core/tee-pager_v2.bin" "$boot/bl32.bin"
sha256sum "$boot/bl32.bin"
