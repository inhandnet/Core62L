#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Read-only verification of SDK images using regular files, never block devices.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
: "${OUT:?}" "${KEYS:?}" "${PACKAGE:?}" "${VER:?}"
fit_label=$(python3 -IB scripts/sdk-security.py fit-name --keys "$KEYS")
p=$PACKAGE
root=${ROOT_IMAGE:-$OUT/root}
tools="$OUT/uboot/tools"
grep -Fxq CONFIG_NO_NET=y "$OUT/uboot/.config"
if grep -Eq '^CONFIG_(NET|NET_LWIP|DM_ETH|CMD_NET)=y' "$OUT/uboot/.config" ||
   LC_ALL=C grep -aEq 'module identity unavailable|Net:   |No ethernet found' "$p/loader/u-boot.img"; then
    echo 'Unexpected U-Boot network initialization or generic identity warning' >&2
    exit 1
fi
rauc=${RAUC:-rauc}
w=$(mktemp -d)
trap 'rm -rf -- "$w"' EXIT
burn=("$p/images/Core62L-BURN-$VER-"*.img)
sd=("$p/images/Core62L-SDFLASH-$VER-"*.img.xz)
ota="$p/images/Core62L-$VER.raucb"
[[ ${#burn[@]} = 1 && ${#sd[@]} = 1 && -f $burn && -f $sd && -f $ota ]]
(cd "$p/images" && sha256sum -c SHA256SUMS)
python3 -IB - "$burn" "$root/rootfs.img" "$p/fitImage" <<'PY'
import sys, os, uuid, struct, zlib, tomllib
from pathlib import Path
def check(ok, field):
    if not ok:
        sys.exit("FAIL "+field)
cfg=tomllib.loads(Path("layout/layout.toml").read_text())
with open(sys.argv[1],"rb") as f:
    f.seek(512)
    h=f.read(512)
    check(h[:8]==b"EFI PART" and uuid.UUID(bytes_le=h[56:72])==uuid.UUID(cfg["image"]["disk_guid"]),"GPT product")
    check(zlib.crc32(h[:16]+bytes(4)+h[20:92])==int.from_bytes(h[16:20],"little"),"GPT header CRC")
    t=f.read(16384)
    check(zlib.crc32(t)==int.from_bytes(h[88:92],"little") and not any(t[128:]),"initial GPT entries")
    check(struct.unpack_from("<QQ",t,32)==(2048,32767) and t[56:68].decode("utf-16le")=="loader","loader")
    expected=cfg["factory"].copy()
    if os.environ.get("FACTORY_RECORD"):
        expected["EFUSE_REQ"]="2"
    for key in ("bootctl_offset","bootctl_offset_redund"):
        f.seek(cfg["raw"][key])
        b=f.read(cfg["image"]["env_size"])
        check(zlib.crc32(b[5:])==int.from_bytes(b[:4],"little"),"bootctl CRC")
        check(dict(x.split("=",1) for x in b[5:].split(b"\0\0")[0].decode().split("\0"))==expected,"slot state")
    for name,path in zip(("rootfs_a","boot_a"),sys.argv[2:]):
        pos,size,_=cfg["partitions"][name]
        check(0<Path(path).stat().st_size<=size*1048576,"slot size")
        f.seek(pos*1048576)
        with open(path,"rb") as src:
            while block:=src.read(2**20):
                check(f.read(len(block))==block,name)
print("PASS GPT and CRC, both factory environments, kernel and root slots")
PY
xz -dc "$sd" > "$w/sd.img"
mcopy -i "$w/sd.img@@1048576" "::${burn##*/}.xz" "$w/burn.xz"
mcopy -i "$w/sd.img@@1048576" ::sysconfig.txt - | cmp - rootfs/sysconfig.txt
xz -dc "$w/burn.xz" | cmp - "$burn"
for file in tiboot3.bin tispl.bin u-boot.img; do
    for image in "$burn" "$w/sd.img"; do
        mcopy -i "$image@@1048576" "::$file" - | cmp - "$p/loader/$file"
    done
done
mdir -b -i "$burn@@1048576" :: > "$w/loader-files"
if [[ -n ${FACTORY_RECORD:-} ]]; then
    mcopy -i "$burn@@1048576" ::EFUSE.BIN - | cmp - "$FACTORY_RECORD"
elif grep -qi 'EFUSE\.BIN' "$w/loader-files"; then
    echo 'unexpected provisioning record on disk' >&2
    exit 1
fi
for f in tiboot3.bin tispl.bin; do
    openssl x509 -inform DER -in "$p/loader/$f" -pubkey -noout > "$w/public"
    openssl x509 -in "$KEYS/boot/custMpk.crt" -pubkey -noout | cmp - "$w/public"
done
mcopy -i "$w/sd.img@@1048576" ::flasher.itb "$w/flasher.itb"
for pair in "control $fit_label fit" 'spl-control custMpk boot'; do
    read -r file label domain <<< "$pair"
    node="/signature/key-$label"
    [[ $(fdtget "$p/$file.dtb" "$node" required) = conf ]]
    fdtget -t bx "$p/$file.dtb" "$node" rsa,modulus |
        python3 -c 'import sys; print(bytes(int(x,16) for x in sys.stdin.read().split()).hex())' > "$w/mod"
    openssl x509 -in "$KEYS/$domain/$label.crt" -noout -modulus | cut -d= -f2 | tr A-F a-f | cmp - "$w/mod"
done
"$tools/fit_check_sign" -f "$p/loader/u-boot.img" -k "$p/spl-control.dtb" > "$w/verify" 2>&1
for img in "$p/fitImage" "$w/flasher.itb"; do
    conf=$(fdtget "$img" /configurations default)
    board=evm
    args=()
    if [[ $img = "$w/flasher.itb" ]]; then
        board=core
        args=(--installer)
    fi
    [[ $conf = "conf-$board" && $(fdtget "$img" "/configurations/$conf" fdt) = "fdt-$board" ]]
    "$tools/dumpimage" -T flat_dt -p 2 -o "$w/$board.dtb" "$img" >/dev/null
    python3 -IB scripts/check-linux.py "$w/$board.dtb" AM62L31 "${args[@]}"
    [[ $(fdtget "$img" "/configurations/$conf/signature" key-name-hint) = "$fit_label" ]]
    "$tools/fit_check_sign" -f "$img" -k "$p/control.dtb" >> "$w/verify" 2>&1
    "$tools/dumpimage" -T flat_dt -p 1 -o "$w/${img##*/}.lz4" "$img" >/dev/null
done
echo 'PASS SDFLASH contains identical BURN, loader, boot certificates and three signed FITs'
# Test the loader's required configuration key on a disposable installer copy.
cp "$w/flasher.itb" "$w/unsigned.itb"
fdtput -r "$w/unsigned.itb" /configurations/conf-core/signature
if "$tools/fit_check_sign" -f "$w/unsigned.itb" -k "$p/control.dtb" > "$w/reject" 2>&1; then
    echo 'Unsigned SD installer was accepted' >&2
    exit 1
fi
grep -Fq 'Failed to verify required signature' "$w/reject"
echo 'PASS required FIT signature rejects an unsigned SD installer'

read_member() {
    lz4 -dc "$w/$1.lz4" | cpio --quiet -i --to-stdout "$2" "/$2" "./$2"
}
read_member flasher.itb etc/sdflash.conf > "$w/card.conf"
read_member flasher.itb init | cmp - filesystem/flasher/init
read_member flasher.itb etc/check-boot | cmp - filesystem/flasher/check-boot
digest=
if [[ -v SDFLASH_LEGACY_PREFIX ]]; then
    digest=$(printf '%s.flasher=1' "$SDFLASH_LEGACY_PREFIX" | sha256sum | cut -d' ' -f1)
fi
grep -Fxq "LEGACY_MARKER_SHA256=$digest" "$w/card.conf"
grep -Fxq "IMAGE_XZ_SHA256=$(sha256sum "$w/burn.xz" | cut -d' ' -f1)" "$w/card.conf"
read_member fitImage init | cmp - filesystem/initramfs/init
read_member fitImage security/etc/rauc/keyring.pem | cmp - "$KEYS/ota/keyring.pem"
read_member fitImage security/etc/som/security.toml | cmp - "${SECURITY_DIR:-$OUT/security}/etc/som/security.toml"
read_member fitImage security/etc/som/ota.conf > "$w/ota.conf"
cmp "$w/ota.conf" "$SECURITY_DIR/etc/som/ota.conf"
record=
if [[ -n ${FACTORY_RECORD:-} ]]; then
    record=$(sha256sum "$FACTORY_RECORD" | cut -d' ' -f1)
fi
grep -Fxq "FACTORY_SHA256=$record" "$w/ota.conf"
read_member fitImage security/etc/som/fit.sha256 > "$w/fit.sha256"
openssl x509 -in "$KEYS/fit/$fit_label.crt" -pubkey -noout | sha256sum | cut -d' ' -f1 | cmp - "$w/fit.sha256"
read_member fitImage etc/verity.conf > "$w/verity"
cmp "$w/verity" "$root/rootfs.verity"
blocks=$(sed -n 's/^VERITY_DATA_BLOCKS=//p' "$w/verity")
[[ $blocks =~ ^[0-9]+$ ]]
veritysetup verify --no-superblock --hash=sha256 --data-block-size=4096 --hash-block-size=4096 \
    --data-blocks="$blocks" --hash-offset="$((blocks*4096))" --salt="$(sed -n 's/^VERITY_SALT=//p' "$w/verity")" \
    "$root/rootfs.img" "$root/rootfs.img" "$(sed -n 's/^VERITY_ROOT_HASH=//p' "$w/verity")"
ring="--keyring=$KEYS/ota/keyring.pem"
"$rauc" info "$ring" --output-format=shell "$ota" > "$w/info"
grep -Fxq "RAUC_MF_COMPATIBLE='Core62L'" "$w/info"
grep -Fxq "RAUC_MF_VERSION='$VER'" "$w/info"
grep -Fxq "RAUC_MF_FORMAT='verity'" "$w/info"
# The bundle was just built here. Skip the exclusive access check, which needs
# the block device node of the build disk. Signature and content are checked.
"$rauc" extract --trust-environment "$ring" "$ota" "$w/ota"
cmp "$w/ota/boot.img" "$p/fitImage"
cmp "$w/ota/rootfs.img" "$root/rootfs.img"
if [[ -n ${LOADER_VERSION:-} ]]; then
    for file in tiboot3.bin tispl.bin u-boot.img; do
        tar -xOf "$w/ota/loader.tar" "$file" | cmp - "$p/loader/$file"
    done
    [[ $(tar -xOf "$w/ota/loader.tar" LOADER_VERSION) = "$LOADER_VERSION" ]]
    tar -xOf "$w/ota/loader.tar" FIT_SHA256 | cmp - "$w/fit.sha256"
    tar -tf "$w/ota/loader.tar" > "$w/tar-files"
    if [[ -n ${FACTORY_RECORD:-} ]]; then
        tar -xOf "$w/ota/loader.tar" EFUSE.BIN | cmp - "$FACTORY_RECORD"
    elif grep -qi 'EFUSE\.BIN' "$w/tar-files"; then
        echo 'unexpected provisioning record in OTA' >&2
        exit 1
    fi
    echo 'PASS matching FIT trust and factory-record policy across disk and OTA'
fi
# The pinned TI profile uses the same certificate for boot, FIT and OTA.
# Always test rejection with an unrelated, valid trust anchor.
openssl req -new -newkey rsa:2048 -nodes -x509 -days 1 -subj /CN=Unrelated-Test-CA \
    -keyout /dev/null -out "$w/unrelated.crt" 2>"$w/openssl.log"
if "$rauc" info --keyring="$w/unrelated.crt" "$ota" > "$w/wrong" 2>&1; then exit 1; fi
grep -qiE 'certificate|signature|verify' "$w/wrong"
echo 'PASS policies, dm-verity, signed RAUC payload and negative trust test'
