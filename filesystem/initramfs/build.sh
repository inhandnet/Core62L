#!/usr/bin/env bash
# build.sh — 生成 Core62L initramfs (framework 5.3)
#
# 工具 (busybox, e2fsprogs, dmsetup, fw_printenv/fw_setenv) 及其依赖库取自同一次
# 构建的 rootfs tar 包, 版本与 rootfs 一致; verity 参数取自 mkimage.sh 的输出。
# cpio 由内核的 gen_init_cpio 生成 (无需 root, 时间戳固定), 再用 lz4 legacy 格式
# 压缩 (内核解压 initramfs 只认 legacy; 注意 FIT 中的内核镜像必须相反, 用 frame 格式)。
# 安全层 (security.md F6) 的目录原样放到 /security, 由 /init 叠到 overlay 中;
# 属主一律 root, 目录 0755、文件 0644 (可执行文件 0755), 例外写在该目录的 .modes
# 中 (每行: 相对路径 权限 uid gid; .modes 本身不打包)。
#
# 用法: ./build.sh <rootfs.tar.zst> <rootfs.verity> <安全层目录> <out.cpio.lz4>
set -euo pipefail

HERE="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd -P)"
SDK_ROOT="$(cd "$HERE/../.." && pwd -P)"
GEN_INIT_CPIO="${GEN_INIT_CPIO:?set path to the built Linux usr/gen_init_cpio}"
LIBDIR=usr/lib/aarch64-linux-gnu

die() { echo "initramfs/build.sh: ERROR: $*" >&2; exit 1; }
[[ $# == 4 ]] || die "用法: $0 <rootfs.tar.zst> <rootfs.verity> <安全层目录> <out.cpio.lz4>"
TAR="$(realpath "$1")"; VERITY="$(realpath "$2")"; SEC="$(realpath "$3")"; OUT="$(realpath -m "$4")"
[[ -d "$SEC" ]] || die "$SEC 不是目录"
[[ -x "$GEN_INIT_CPIO" ]] || die "缺少 $GEN_INIT_CPIO (先编译内核)"
for t in zstd lz4 readelf; do command -v "$t" >/dev/null || die "缺少 $t"; done
grep -q '^VERITY_ROOT_HASH=' "$VERITY" || die "$VERITY 不是 mkimage.sh 的 verity 参数文件"
EPOCH="${SOURCE_DATE_EPOCH:-$(stat -c %Y "$TAR")}"

WORK="$(mktemp -d /tmp/core62l-initramfs.XXXXXX)"
trap 'rm -rf "$WORK"' EXIT
ROOT="$WORK/root"
mkdir "$ROOT"
# --ignore-zeros: read to the end of the stream (no SIGPIPE for zstd under pipefail)
zstd -dc "$TAR" | tar -C "$ROOT" -x --ignore-zeros --wildcards --no-same-owner \
	./usr/bin/busybox ./usr/sbin/mke2fs ./usr/sbin/e2fsck ./usr/sbin/dmsetup ./usr/sbin/blkid \
	'./usr/bin/fw_*' ./etc/mke2fs.conf "./$LIBDIR/*" ./usr/lib/ld-linux-aarch64.so.1

LIST="$WORK/list"
{
	for d in / /dev /proc /sys /run /tmp /mnt /etc /usr /usr/bin /usr/sbin \
		 /usr/lib "/$LIBDIR" /lower /newroot /layers /security; do
		echo "dir $d 0755 0 0"
	done
	# merged-usr, as in Debian: /init uses #!/bin/busybox
	for l in bin sbin lib; do echo "slink /$l usr/$l 0777 0 0"; done
	echo "slink /etc/mtab ../proc/self/mounts 0777 0 0"	# e2fsprogs check mount state
	echo "nod /dev/console 0600 0 0 c 5 1"
	echo "nod /dev/null 0666 0 0 c 1 3"
	echo "file /init $HERE/init 0755 0 0"
	echo "file /etc/verity.conf $VERITY 0644 0 0"
	echo "file /etc/mke2fs.conf $ROOT/etc/mke2fs.conf 0644 0 0"
} > "$LIST"

# Add a file from the extracted rootfs, resolving symlinks to the real file.
declare -A SEEN
add_file() {	# <path in rootfs, no leading slash> <mode>
	local real
	[[ -n "${SEEN[$1]:-}" ]] && return 0
	SEEN[$1]=1
	real="$(realpath -e "$ROOT/$1")" || die "rootfs 中缺少 /$1"
	echo "file /$1 $real $2 0 0" >> "$LIST"
}
# Add an ELF and, recursively, the shared libraries it needs.
add_elf() {
	local lib
	add_file "$1" 0755
	while read -r lib; do
		[[ -e "$ROOT/$LIBDIR/$lib" ]] || die "找不到 /$1 依赖的 $lib"
		[[ -n "${SEEN[$LIBDIR/$lib]:-}" ]] || add_elf "$LIBDIR/$lib"
	done < <(readelf -d "$ROOT/$1" | sed -n 's/.*(NEEDED).*\[\(.*\)\]/\1/p')
}

add_file usr/lib/ld-linux-aarch64.so.1 0755
for bin in usr/bin/busybox usr/sbin/mke2fs usr/sbin/e2fsck usr/sbin/dmsetup usr/sbin/blkid usr/bin/fw_printenv; do
	add_elf "$bin"
done
echo "slink /usr/bin/fw_setenv fw_printenv 0777 0 0" >> "$LIST"
[[ "$(readlink "$ROOT/usr/bin/fw_setenv")" == fw_printenv ]] || die "fw_setenv 不是 fw_printenv 的链接"

# 安全层: 权限默认值与 .modes 中的例外
declare -A MODES
if [[ -f "$SEC/.modes" ]]; then
	while read -r path mode uid gid; do
		[[ -z "$path" || "$path" == \#* ]] && continue
		[[ "$mode" =~ ^[0-7]{3,4}$ && "$uid" =~ ^[0-9]+$ && "$gid" =~ ^[0-9]+$ ]] ||
			die "$SEC/.modes: 格式错误: $path $mode $uid $gid"
		[[ -e "$SEC/$path" || -L "$SEC/$path" ]] || die "$SEC/.modes: 没有 $path"
		MODES[$path]="$mode $uid $gid"
	done < "$SEC/.modes"
fi
while IFS= read -r -d '' p; do
	rel="${p#"$SEC"/}"
	[[ "$rel" == .modes ]] && continue
	if [[ -L "$p" ]]; then
		echo "slink /security/$rel $(readlink "$p") 0777 0 0"
	elif [[ -d "$p" ]]; then
		echo "dir /security/$rel ${MODES[$rel]:-0755 0 0}"
	elif [[ -f "$p" ]]; then
		[[ -x "$p" ]] && def="0755 0 0" || def="0644 0 0"
		echo "file /security/$rel $p ${MODES[$rel]:-$def}"
	else
		die "安全层只能包含普通文件、目录与符号链接: $rel"
	fi
done < <(find "$SEC" -mindepth 1 -print0) >> "$LIST"

sort -u "$LIST" -o "$LIST"	# 顺序固定, 可重复构建; dir 行按路径排序后仍先于其内容
"$GEN_INIT_CPIO" -t "$EPOCH" "$LIST" > "$WORK/initramfs.cpio"
lz4 -l -9 -f -q "$WORK/initramfs.cpio" "$OUT"
echo "done: $OUT ($(stat -c %s "$WORK/initramfs.cpio") bytes cpio -> $(stat -c %s "$OUT") bytes lz4)"
