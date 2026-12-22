#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd "$(dirname "$0")/.."
u="$PWD/board-support/ti-u-boot-2026.01+git"
o="${OUT:?}/uboot"
loader=${LOADER_VERSION:-1.0.0}
[[ $loader =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
export GIT_CEILING_DIRECTORIES="$PWD/board-support" KBUILD_BUILD_USER=builder KBUILD_BUILD_HOST=local
build=(make -C "$u" O="$o" ARCH=arm CROSS_COMPILE="${CROSS_COMPILE:?}" -j"${JOBS:-6}")
"${build[@]}" am62lx_evm_defconfig
"$u/scripts/config" --file "$o/.config" --set-str LOCALVERSION "-core62l-$loader" -d LOCALVERSION_AUTO -e CORE62L_AB -e SPL_FIT_SIGNATURE -e SPL_RSA -e SPL_RSA_VERIFY -e LZ4 \
    -d BOOTSTD -d EFI_LOADER -d CMD_BOOTEFI_SELFTEST -e USE_BOOTCOMMAND \
    --set-str BOOTCOMMAND startup --set-val BOOTDELAY -2 --set-str ENV_SOURCE_FILE core62l-ab \
    -d ENV_IS_NOWHERE -e ENV_IS_IN_MMC -e ENV_REDUNDANT -e ENV_WRITEABLE_LIST \
    -e ENV_ACCESS_IGNORE_FORCE -e PARTITION_TYPE_GUID -e SYS_CONSOLE_IS_IN_ENV -e SYS_DEVICE_NULLDEV \
    --set-val ENV_SIZE 0x2000 --set-val ENV_OFFSET 0x40000 --set-val ENV_OFFSET_REDUND 0x60000
case ${CORE62L_PROVISION:-0} in
    0) ;;
    1) "$u/scripts/config" --file "$o/.config" -e CMD_FUSE -e CMD_FUSE_WRITEBUFF -e K3_FUSE -e CORE62L_PROVISION -e ASYMMETRIC_KEY_TYPE -e ASYMMETRIC_PUBLIC_KEY_SUBTYPE -e X509_CERTIFICATE_PARSER -e RSA_VERIFY_WITH_PKEY ;;
    *) echo 'Invalid provisioning profile' >&2; exit 1 ;;
esac
"${build[@]}" olddefconfig
if [[ ${CORE62L_PROVISION:-0} == 1 ]]; then
    grep -Fx 'CONFIG_CORE62L_PROVISION=y' "$o/.config"
else
    ! grep -Eq '^CONFIG_(CORE62L_PROVISION|CMD_FUSE|CMD_FUSE_WRITEBUFF|K3_FUSE)=y' "$o/.config" || exit 1
fi
for opt in NO_NET CORE62L_AB SPL_FIT_SIGNATURE SPL_RSA_VERIFY FIT_SIGNATURE ENV_IS_IN_MMC ENV_REDUNDANT ENV_WRITEABLE_LIST PARTITION_TYPE_GUID LZ4; do
    grep -Fx "CONFIG_$opt=y" "$o/.config"
done
"${build[@]}" u-boot.bin spl/u-boot-spl.bin
