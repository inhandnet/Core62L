#!/bin/bash
# Create a replacement ARM64 base. Review and explicitly pin its checksum before use.
set -euo pipefail

HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd -P)"
SUITE=trixie
MIRROR="${MIRROR:-https://deb.debian.org/debian}"
MIRROR_SECURITY="${MIRROR_SECURITY:-${MIRROR%/debian}/debian-security}"
NAME="debian13-server-base-$(date +%Y%m%d).tar.zst"
OUT="${1:?supply new path ending .tar.zst}"
[[ "$OUT" = *.tar.zst ]]

die() { echo "build.sh: ERROR: $*" >&2; exit 1; }
[[ "$(id -u)" == 0 ]] || die "需要 root 运行: sudo $0"
command -v mmdebstrap >/dev/null || die "缺少 mmdebstrap (sudo apt-get install mmdebstrap)"
[[ -e /proc/sys/fs/binfmt_misc/qemu-aarch64 ]] || die "未注册 aarch64 binfmt (sudo apt-get install qemu-user-static)"

[[ ! -e "$OUT" ]] || die "$OUT 已存在"
mkdir -p "$(dirname "$OUT")"

PKGS="$(sed -e 's/#.*//' "$HERE/packages.list" | xargs | tr ' ' ',')"
[[ -n "$PKGS" ]] || die "packages.list 为空"

echo "suite=$SUITE mirror=$MIRROR"
echo "packages: $PKGS"
echo "output:   $OUT"

mmdebstrap \
  --mode=root \
  --architectures=arm64 \
  --variant=apt \
  --aptopt='APT::Install-Recommends "false"' \
  --aptopt='APT::Install-Suggests "false"' \
  --aptopt='Acquire::Languages "none"' \
  --dpkgopt='path-exclude=/usr/share/man/*' \
  --dpkgopt='path-exclude=/usr/share/info/*' \
  --dpkgopt='path-exclude=/usr/share/doc/*' \
  --dpkgopt='path-include=/usr/share/doc/*/copyright' \
  --dpkgopt='path-exclude=/usr/share/locale/*' \
  --dpkgopt='path-exclude=/usr/share/lintian/*' \
  --dpkgopt='path-exclude=/usr/lib/*/NetworkManager/*/libnm-device-plugin-adsl.so' \
  --dpkgopt='path-exclude=/usr/lib/*/NetworkManager/*/libnm-device-plugin-bluetooth.so' \
  --dpkgopt='path-exclude=/usr/lib/*/NetworkManager/*/libnm-device-plugin-team.so' \
  --dpkgopt='path-exclude=/usr/lib/firmware/rtl_bt/*' \
  --dpkgopt='path-exclude=/usr/lib/firmware/rtl_nic/*' \
  --dpkgopt='path-exclude=/usr/lib/firmware/rtlwifi/*' \
  --dpkgopt='path-exclude=/usr/lib/firmware/rtw88/*' \
  --dpkgopt='path-exclude=/usr/lib/firmware/rtw89/*' \
  --dpkgopt='path-exclude=/usr/lib/firmware/realtek/*' \
  --dpkgopt='path-include=/usr/lib/firmware/rtw88/rtw8821c_fw.bin' \
  --dpkgopt='path-include=/usr/lib/firmware/rtl_bt/rtl8821cs_fw.bin' \
  --dpkgopt='path-include=/usr/lib/firmware/rtl_bt/rtl8821cs_config.bin' \
  --dpkgopt='path-include=/usr/lib/firmware/rtl_bt/rtl8761b_config.bin' \
  --include="$PKGS" \
  --customize-hook="install -m 0644 -o root -g root $HERE/pam-configs/som-faillock-preauth $HERE/pam-configs/som-faillock \"\$1/usr/share/pam-configs/\"" \
  --customize-hook='chroot "$1" env DEBIAN_FRONTEND=noninteractive pam-auth-update --enable som-faillock-preauth som-faillock' \
  --customize-hook='rm -f "$1"/etc/resolv.conf "$1"/etc/ssh/ssh_host_* "$1"/var/lib/systemd/random-seed; echo localhost > "$1/etc/hostname"' \
  "$SUITE" "$OUT" \
  "deb $MIRROR $SUITE main non-free-firmware" \
  "deb $MIRROR $SUITE-updates main non-free-firmware" \
  "deb $MIRROR_SECURITY $SUITE-security main non-free-firmware"

# 自检; 不通过时删除产物, 免得下次因"已存在"而无法重建
check_failed() { rm -f "$OUT"; die "$@"; }
# 属主: chroot 根目录若被改成非 root, mmdebstrap 会把所有文件压成 0/0
[[ "$(zstd -dc "$OUT" | tar --numeric-owner -tvf - ./etc/shadow | awk '{print $2}')" == 0/42 ]] ||
  check_failed "tar 包丢失文件属主 (/etc/shadow 应为 0/42)"
# 本项目装入的文件须属 root、他人不可写 (mmdebstrap 的 copy-in 会保留主机属主, 1000 即 edge)
[[ "$(zstd -dc "$OUT" | tar --numeric-owner -tvf - ./usr/share/pam-configs/som-faillock \
  ./usr/share/pam-configs/som-faillock-preauth | awk '{print $1, $2}' | sort -u)" == "-rw-r--r-- 0/0" ]] ||
  check_failed "pam-configs 中本项目的文件应为 root 所有、0644"
# 登录失败锁定 (pam_faillock, 参数在安全层的 /etc/security/faillock.conf) 须已进入 PAM 栈
[[ "$(zstd -dc "$OUT" | tar -xOf - ./etc/pam.d/common-auth ./etc/pam.d/common-account | grep -c 'pam_faillock.so')" == 3 ]] ||
  check_failed "PAM 中没有启用 pam_faillock (preauth、authfail、account 应各一行)"
# pam_pwquality 默认做字典检查, 没有字典时拒绝所有口令
zstd -dc "$OUT" | tar -tf - ./var/cache/cracklib/cracklib_dict.pwd >/dev/null 2>&1 ||
  check_failed "缺少 cracklib 字典 (/var/cache/cracklib/cracklib_dict.pwd)"

sha256sum "$OUT"
