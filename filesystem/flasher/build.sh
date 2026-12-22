#!/usr/bin/env bash
# build.sh — 生成 SDFLASH 刷机 initramfs (framework 5.1.5a)
#
# 只含静态链接的 busybox (取自 rootfs 基础包, busybox-static)、做 eMMC sanitize 的 mmc
# (mmc-utils, 连同 libc)、/init 与刷机配置 (/etc/sdflash.conf: 镜像文件名、压缩包的 sha256、
# 大小、盘头与其余部分各自的 sha256、数据分区起点)。
# 配置随 initramfs 一起签进 flasher.itb, 卡上的镜像被替换或损坏时刷机程序拒绝写入。
# cpio 由内核的 gen_init_cpio 生成 (无需 root, 时间戳固定), 用 lz4 legacy 格式压缩。
#
# 用法: ./build.sh <rootfs base .tar.zst> <sdflash.conf> <out.cpio.lz4>
set -euo pipefail

HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd -P)"
SDK_ROOT="$(cd "$HERE/../.." && pwd -P)"
GEN_INIT_CPIO="${GEN_INIT_CPIO:?set path to the built Linux usr/gen_init_cpio}"

die() { echo "flasher/build.sh: ERROR: $*" >&2; exit 1; }
[[ $# == 3 ]] || die "用法: $0 <rootfs base .tar.zst> <sdflash.conf> <out.cpio.lz4>"
TAR="$(realpath "$1")"; CONF="$(realpath "$2")"; OUT="$(realpath -m "$3")"
[[ -x "$GEN_INIT_CPIO" ]] || die "缺少 $GEN_INIT_CPIO (先编译内核)"
for t in zstd lz4 readelf; do command -v "$t" >/dev/null || die "缺少 $t"; done
for k in VERSION IMAGE IMAGE_XZ_SHA256 IMAGE_SIZE HEAD_MIB HEAD_SHA256 BODY_SHA256 DATA_STARTS_MIB LEGACY_MARKER_SHA256; do
	grep -q "^$k=" "$CONF" || die "$CONF 缺少 $k"
done
EPOCH="${SOURCE_DATE_EPOCH:-$(stat -c %Y "$TAR")}"

WORK="$(mktemp -d /tmp/core62l-flasher.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT
LIBDIR=usr/lib/aarch64-linux-gnu
# --ignore-zeros: tar reads to the end of the stream instead of stopping at the
# end-of-archive blocks, so zstd never gets SIGPIPE (pipefail, exit 141)
zstd -dc "$TAR" | tar -C "$WORK" -x --ignore-zeros --no-same-owner ./usr/bin/busybox ./usr/bin/mmc \
	"./$LIBDIR/libc.so.6" "./$LIBDIR/ld-linux-aarch64.so.1"
BUSYBOX="$WORK/usr/bin/busybox"
readelf -l "$BUSYBOX" | grep -q 'INTERP' && die "busybox 不是静态链接 (需要 busybox-static)"
# mmc (mmc-utils) 做 eMMC sanitize, 只依赖 libc
[[ "$(readelf -d "$WORK/usr/bin/mmc" | sed -n 's/.*(NEEDED).*\[\(.*\)\]/\1/p' | sort | xargs)" == \
	"ld-linux-aarch64.so.1 libc.so.6" ]] || die "mmc 依赖了 libc 以外的库"

{
	for d in / /dev /proc /sys /mnt /etc /usr /usr/bin /usr/sbin /usr/lib "/$LIBDIR"; do
		echo "dir $d 0755 0 0"
	done
	for l in bin sbin lib; do echo "slink /$l usr/$l 0777 0 0"; done
	echo "slink /usr/lib/ld-linux-aarch64.so.1 aarch64-linux-gnu/ld-linux-aarch64.so.1 0777 0 0"
	echo "nod /dev/console 0600 0 0 c 5 1"
	echo "nod /dev/null 0666 0 0 c 1 3"
	echo "file /init $HERE/init 0755 0 0"
	echo "file /etc/check-boot $HERE/check-boot 0644 0 0"
	echo "file /etc/sdflash.conf $CONF 0644 0 0"
	echo "file /usr/bin/busybox $BUSYBOX 0755 0 0"
	echo "file /usr/bin/mmc $WORK/usr/bin/mmc 0755 0 0"
	for lib in libc.so.6 ld-linux-aarch64.so.1; do echo "file /$LIBDIR/$lib $WORK/$LIBDIR/$lib 0755 0 0"; done
} | sort -u > "$WORK/list"
"$GEN_INIT_CPIO" -t "$EPOCH" "$WORK/list" > "$WORK/initramfs.cpio"
lz4 -l -9 -f -q "$WORK/initramfs.cpio" "$OUT"
echo "done: $OUT ($(stat -c %s "$WORK/initramfs.cpio") bytes cpio -> $(stat -c %s "$OUT") bytes lz4)"
