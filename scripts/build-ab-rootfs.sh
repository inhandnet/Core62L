#!/usr/bin/env bash
# Assemble the pinned arm64 base without executing maintainer scripts or target binaries.
set -euo pipefail
export LC_ALL=C
umask 022
cd "$(dirname "$0")/.."
die() { echo "$*" >&2; exit 1; }
[[ $EUID = 0 && $# = 5 ]] || die "usage: sudo $0 BASE MODULES NEW_OUTPUT VERSION EPOCH"
TAR=$(realpath -e "$1")
MODS=$(realpath -e "$2")
VERSION=$4 EPOCH=$5
[[ $VERSION =~ ^V[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.]+)?$ && $EPOCH =~ ^[0-9]+$ ]] || die 'invalid version or epoch'
echo "$(cat filesystem/debian/base.sha256)  $TAR" | sha256sum -c -
mkdir -m 0700 "$3"
OUT=$(realpath -e "$3")/rootfs
WORK=$(mktemp -d)
trap 'rm -rf -- "$WORK"' EXIT
root="$WORK/root"
mkdir "$root"
tar --zstd -C "$root" --numeric-owner --xattrs --xattrs-include='*' -xpf "$TAR"
[[ -L "$root/lib" && -d "$root/usr/lib" && ! -L "$root/usr/lib" ]] || die "invalid Debian tree"
# Debian ships both Debian-signed and upstream-signed wireless databases.
# The kernel trusts the upstream signers. Select the database and its signature together.
update-alternatives --root "$root" --set regulatory.db /lib/firmware/regulatory.db-upstream
for file in regulatory.db regulatory.db.p7s; do
    [[ $(readlink "$root/usr/lib/firmware/$file") == "/etc/alternatives/$file" &&
       $(readlink "$root/etc/alternatives/$file") == "/lib/firmware/$file-upstream" &&
       -s "$root/usr/lib/firmware/$file-upstream" ]] || die "incorrect regulatory database link: $file"
done
# Do not inherit the base archive builder's hostname.
printf 'core62l\n' > "$root/etc/hostname"
sed -i -E '/^127\.0\.1\.1[[:space:]]/d' "$root/etc/hosts"
printf '\n127.0.1.1\tcore62l\n' >> "$root/etc/hosts"
# Root must be locked and first enrollment must create the only interactive user.
awk -F: '$1=="root" && $2~/^[!*]/ {ok=1} END {exit !ok}' "$root/etc/shadow" || die 'root is not locked'
awk -F: '$3>=1000 && $3<60000 {exit 1}' "$root/etc/passwd" || die 'unexpected base account'
for layer in rootfs/enroll filesystem/overlay "$MODS/usr"; do
    dest=$root
    if [[ $layer = "$MODS/usr" ]]; then dest="$root/usr"; fi
    tar -C "$layer" --owner=0 --group=0 --numeric-owner --mode='u=rwX,go=rX' -cf - . |
        tar -C "$dest" --no-overwrite-dir -xpf -
done
install -D -m644 layout/bootctl-default.env "$root/usr/lib/som-ota/bootctl-default.env"
install -D -m644 rootfs/board/etc/systemd/system.conf.d/60-core62l-watchdog.conf "$root/etc/systemd/system.conf.d/60-core62l-watchdog.conf"
mkdir -p "$root"/{boot/firmware,userdata,persist,audit,etc/rauc}
chmod 0700 "$root/audit"
chmod 0600 "$root"/etc/NetworkManager/system-connections/*.nmconnection
ln -sfn /run/rauc/system.conf "$root/etc/rauc/system.conf"
ln -sfn /run/NetworkManager/resolv.conf "$root/etc/resolv.conf"
ln -sfn /dev/null "$root/etc/systemd/system/sshd-keygen.service"
ln -sfn core62l-enroll.target "$root/etc/systemd/system/default.target"
cat > "$root/etc/apt/sources.list" <<'REPOS'
deb https://deb.debian.org/debian trixie main non-free-firmware
deb https://deb.debian.org/debian trixie-updates main non-free-firmware
deb https://deb.debian.org/debian-security trixie-security main non-free-firmware
REPOS
: >"$root/etc/fstab"
: >"$root/etc/machine-id"
rm -f "$root"/etc/ssh/ssh_host_* "$root"/var/lib/systemd/random-seed "$root"/etc/apt/auth.conf
for s in som-ota-config som-bootctl-rebuild som-audit-boot som-audit-access som-mark-good NetworkManager ModemManager bluetooth; do
    test -f "$root/usr/lib/systemd/system/$s.service" || die "missing service $s"
    ln -sfn "/usr/lib/systemd/system/$s.service" "$root/etc/systemd/system/multi-user.target.wants/$s.service"
done
# Docker's socket pulls in the daemon and containerd on demand. The two
# built-in kernel features need no early modprobe service.
rm -f "$root"/etc/systemd/system/multi-user.target.wants/{docker,containerd}.service
for feature in configfs efi_pstore; do
    ln -sfn /dev/null "$root/etc/systemd/system/modprobe@$feature.service"
done
for file in usr/lib/firmware/{rtw88/rtw8821c_fw.bin,rtl_bt/rtl8821cs_{fw,config}.bin} \
            usr/bin/{rauc,mmcli,nmcli,bluetoothctl,fw_printenv,python3,ssh-keygen} \
            usr/sbin/{sshd,pppd,dmsetup,core62lctl} usr/lib/aarch64-linux-gnu/security/{pam_faillock,pam_pwquality}.so; do
    test -s "$root/$file" || die "missing $file"
done
for ko in rtw88_8821cs btrtl hci_uart option usb_wwan ppp_generic ppp_async qmi_wwan cdc_mbim cdc-wdm; do
    test -n "$(find "$root/usr/lib/modules" -name "$ko.ko" -print -quit)" || die "missing module $ko"
done
for id in 6002 0904; do
    grep -qi "usb:v2C7Cp$id" "$root"/usr/lib/modules/*/modules.alias || die "missing $id"
done
printf 'PRODUCT=Core62L\nVERSION=%s\nLAYOUT=ab1\n' "$VERSION" >"$root/etc/core62l-release"
printf 'SOM_PRODUCT=Core62L\nSOM_VERSION=%s\nSOM_BUILD_TIME=%s\n' \
    "$VERSION" "$(date -u -d "@$EPOCH" +%FT%TZ)" >"$root/etc/som-release"
# systemd uses the file's mtime as a minimum clock when the RTC is invalid.
install -m644 /dev/null "$root/usr/lib/clock-epoch"
touch -d "@$EPOCH" "$root/usr/lib/clock-epoch"
dpkg-query --admindir="$root/var/lib/dpkg" -W -f '${Package}\t${Version}\t${Architecture}\t${source:Package}\t${source:Version}\n' > "$OUT.packages.tsv"
SLOT_BYTES=$(python3 -IB -c 'import tomllib; print(tomllib.load(open("layout/layout.toml","rb"))["partitions"]["rootfs_a"][1]*1048576)')
BLOCK=4096
UUID=00000000-0000-0000-0000-000000000000
SALT=$(printf 'Core62L rootfs verity' | sha256sum | cut -d' ' -f1)
mkfs.erofs --quiet -zlz4hc -C65536 -T"$EPOCH" -U "$UUID" "$OUT.img" "$WORK/root"
DATA="$(stat -c %s "$OUT.img")"
(( DATA % BLOCK == 0 )) || die "erofs 镜像大小 $DATA 不是 $BLOCK 的整数倍"
BLOCKS=$((DATA / BLOCK))
VOPTS=(--no-superblock --hash=sha256 --data-block-size=$BLOCK --hash-block-size=$BLOCK
       --data-blocks=$BLOCKS --hash-offset=$DATA --salt="$SALT")
ROOT="$(veritysetup format "${VOPTS[@]}" "$OUT.img" "$OUT.img" | awk '/^Root hash:/ {print $3}')"
[[ -n "$ROOT" ]] || die "veritysetup 未输出根哈希"
veritysetup verify "${VOPTS[@]}" "$OUT.img" "$OUT.img" "$ROOT" || die "哈希树自检失败"
TOTAL="$(stat -c %s "$OUT.img")"
(( TOTAL <= SLOT_BYTES )) || die "镜像 $TOTAL 字节超过 rootfs 槽 $SLOT_BYTES 字节"

cat > "$OUT.verity" <<EOF
# dm-verity parameters for $(basename "$OUT").img (hash tree follows the data)
VERITY_DATA_BLOCKS=$BLOCKS
VERITY_HASH_START=$BLOCKS
VERITY_BLOCK_SIZE=$BLOCK
VERITY_ALG=sha256
VERITY_SALT=$SALT
VERITY_ROOT_HASH=$ROOT
EOF

fsck.erofs "$OUT.img"
if [[ -n ${SUDO_UID:-} ]]; then chown "$SUDO_UID:$SUDO_GID" "$OUT".* "$(dirname "$OUT")"; fi
echo "PASS EROFS and dm-verity, $TOTAL bytes in slot of $SLOT_BYTES"
