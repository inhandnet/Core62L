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
# Every user can find ifconfig and similar tools. Login shells use profile.d.
sed -i 's|^ENV_PATH[[:space:]].*|ENV_PATH\tPATH=/usr/local/bin:/usr/bin:/bin:/usr/local/sbin:/usr/sbin:/sbin|' "$root/etc/login.defs"
grep -q '^ENV_PATH.*:/usr/sbin' "$root/etc/login.defs" || die 'user PATH not updated'
# Groups for the udev rules. The first user joins them during enrollment.
for group in gpio i2c spi tee; do
    grep -q "^$group:" "$root/etc/group" || groupadd -R "$root" -r "$group"
done
# OP-TEE logins by group are checked by the kernel, also for root.
usermod -R "$root" -aG tee root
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
# Programs that use the OpenSSL of the system can use keys in OP-TEE without a setting.
{ printf '\n# Private keys in OP-TEE, see openssl-tee.cnf\n'; sed '1,/^\.include/d' "$root/etc/ssl/openssl-tee.cnf"; } >> "$root/etc/ssl/openssl.cnf"
grep -q '^pkcs11 = pkcs11_sect' "$root/etc/ssl/openssl.cnf" || die 'OpenSSL does not use OP-TEE'
install -D -m644 layout/bootctl-default.env "$root/usr/lib/som-ota/bootctl-default.env"
install -D -m644 rootfs/board/etc/systemd/system.conf.d/60-som-watchdog.conf "$root/etc/systemd/system.conf.d/60-som-watchdog.conf"
mkdir -p "$root"/{boot/firmware,userdata,persist,audit,etc/rauc}
chmod 0700 "$root/audit"
chmod 0600 "$root"/etc/NetworkManager/system-connections/*.nmconnection
ln -sfn /run/rauc/system.conf "$root/etc/rauc/system.conf"
ln -sfn /run/NetworkManager/resolv.conf "$root/etc/resolv.conf"
ln -sfn /dev/null "$root/etc/systemd/system/sshd-keygen.service"
ln -sfn som-enroll.target "$root/etc/systemd/system/default.target"
cat > "$root/etc/apt/sources.list" <<'REPOS'
deb https://deb.debian.org/debian trixie main non-free-firmware
deb https://deb.debian.org/debian trixie-updates main non-free-firmware
deb https://deb.debian.org/debian-security trixie-security main non-free-firmware
REPOS
: >"$root/etc/fstab"
: >"$root/etc/machine-id"
rm -f "$root"/etc/ssh/ssh_host_* "$root"/var/lib/systemd/random-seed "$root"/etc/apt/auth.conf
for s in som-ota-config som-bootctl-rebuild som-audit-boot som-audit-access som-mark-good som-exitrd som-docker-autostart NetworkManager ModemManager bluetooth; do
    test -f "$root/usr/lib/systemd/system/$s.service" || die "missing service $s"
    ln -sfn "/usr/lib/systemd/system/$s.service" "$root/etc/systemd/system/multi-user.target.wants/$s.service"
done
# Installed tools stay available, but these units do not run at boot: periodic
# sampling and maintenance, waiting for a network, log forwarding without a
# server, and a login on the display. Docker starts on demand.
# systemctl would also run update-rc.d inside the target for units with an old init
# script. That needs arm64 emulation, and systemd ignores those scripts anyway.
sctl() { SYSTEMCTL_SKIP_SYSV=1 systemctl --root="$root" "$@"; }
sctl disable sysstat.service rsyslog.service e2scrub_reap.service e2scrub_all.timer \
    apt-daily.timer apt-daily-upgrade.timer dpkg-db-backup.timer \
    docker.service containerd.service getty@tty1.service
sctl --global disable mpris-proxy.service
# These kernel features are built in, absent or loaded on demand.
sctl mask NetworkManager-wait-online.service \
    modprobe@{configfs,efi_pstore,drm,fuse}.service
rm -f "$root/etc/systemd/system/network-online.target.wants/NetworkManager-wait-online.service"
# Every unit enabled or masked in the image has been reviewed. A changed base
# archive or overlay must update the list together with the reason.
(cd "$root/etc/systemd" && find system user -type l -printf '%p -> %l\n') | LC_ALL=C sort > "$WORK/units"
diff -u filesystem/debian/enabled-units.list "$WORK/units" ||
    die 'enabled units differ from filesystem/debian/enabled-units.list'
for file in usr/lib/firmware/{rtw88/rtw8821c_fw.bin,rtl_bt/rtl8821cs_{fw,config}.bin} \
            usr/bin/{rauc,mmcli,nmcli,bluetoothctl,fw_printenv,python3,ssh-keygen} \
            usr/bin/{tee-key,openssl,pkcs11-tool,socat} usr/sbin/tee-supplicant \
            usr/lib/aarch64-linux-gnu/libckteec.so.0 usr/lib/systemd/system/tee-proxy@.service \
            usr/lib/systemd/system/tee-supplicant.service.d/50-som.conf \
            usr/sbin/{sshd,pppd,dmsetup,somctl,factory-reset} usr/lib/aarch64-linux-gnu/security/{pam_faillock,pam_pwquality}.so; do
    test -s "$root/$file" || die "missing $file"
done
# This provider is an overlay binary, outside the pinned Debian archive.
(cd "$root" && sha256sum -c -) < filesystem/pkcs11-provider/SHA256SUMS
for ko in rtw88_8821cs btrtl hci_uart option usb_wwan ppp_generic ppp_async qmi_wwan cdc_mbim cdc-wdm; do
    test -n "$(find "$root/usr/lib/modules" -name "$ko.ko" -print -quit)" || die "missing module $ko"
done
for id in 6002 0904; do
    grep -qi "usb:v2C7Cp$id" "$root"/usr/lib/modules/*/modules.alias || die "missing $id"
done
printf 'SOM_PRODUCT=Core62L\nSOM_VERSION=%s\nSOM_BUILD_TIME=%s\nSOM_LAYOUT=ab1\n' \
    "$VERSION" "$(date -u -d "@$EPOCH" +%FT%TZ)" >"$root/etc/som-release"
# systemd uses the file's mtime as a minimum clock when the RTC is invalid.
install -m644 /dev/null "$root/usr/lib/clock-epoch"
touch -d "@$EPOCH" "$root/usr/lib/clock-epoch"
# This log only names the temporary build directory.
rm -f "$root/var/log/alternatives.log"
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
