#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Read-only verifier for the Core62L raw SD file and CI component directory."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import stat
import struct
import sys

MIB = 1024 * 1024
LOADERS = ("tiboot3.bin", "tispl.bin", "u-boot.img")
DT = "ti/k3-am62l3-evm.dtb"
FILES = {f"boot/{k}": k for k in LOADERS} | {
    "linux/arch/arm64/boot/Image": "/boot/Image",
    f"linux/arch/arm64/boot/dts/{DT}": f"/boot/dtb/{DT}",
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def regular(path):
    # O_PATH never opens a device for I/O. Pin the verified inode before reading.
    handle = os.open(path, os.O_PATH | os.O_NOFOLLOW)
    try:
        before = os.fstat(handle)
        require(stat.S_ISREG(before.st_mode), "regular file required")
        return open(f"/proc/self/fd/{handle}", "rb")
    finally:
        os.close(handle)


def read(path, limit):
    with regular(path) as file:
        data = file.read(limit + 1)
    require(0 < len(data) <= limit, "unexpected component size")
    return data


def sha(data):
    return hashlib.sha256(data).hexdigest()


def component_sums(folder):
    sums = {}
    for line in read(folder / "components.sha256", MIB).decode("ascii").splitlines():
        digest, name = line.split("  ", 1)
        require(name not in sums and re.fullmatch("[0-9a-f]{64}", digest), "component manifest")
        sums[name] = digest
    return sums


def references(folder):
    sums = component_sums(folder)
    expected = {}
    for name, dest in FILES.items():
        data = read(folder / name, 64*MIB)
        require(sums.get(name) == sha(data), "CI digest " + name)
        if dest in LOADERS[:2]:
            require(data[:2] == b"\x30\x82", "TI container prefix")
        elif dest == "/boot/Image":
            require(data[56:60] == b"ARM\x64", "AArch64 kernel")
            matches = set(re.findall(rb"Linux version ([a-zA-Z0-9._+-]+) ", data))
            require(len(matches) == 1, "kernel release")
            version = matches.pop().decode("ascii")
            require(version == read(folder / "linux/include/config/kernel.release", 256).decode().strip(), "kernel release mismatch")
        else:
            require(data[:4] == b"\xd0\x0d\xfe\xed" and 40 <= int.from_bytes(data[4:8], "big") <= len(data), "FDT/FIT header")
        expected[dest] = sums[name]
    return expected, version


def u16(b, off):
    return struct.unpack_from("<H", b, off)[0]


def u32(b, off):
    return struct.unpack_from("<I", b, off)[0]


def region(file, start, length):
    def fetch(offset, size):
        require(0 <= offset and 0 <= size <= 64*MIB and offset + size <= length, "range outside partition")
        data = os.pread(file.fileno(), size, start + offset)
        require(len(data) == size, "short read")
        return data
    return fetch


def fat32(get, start, sectors, expected):
    b = get(0, 512)
    spc, reserved, nfats, nfat, root = b[13], u16(b, 14), b[16], u32(b, 36), u32(b, 44)
    require(b[-2:] == b"\x55\xaa" and u16(b, 11) == 512 and u32(b, 32) == sectors and
            u32(b, 28) == start and u16(b, 17) == u16(b, 19) == u16(b, 22) == 0 and
            spc in (1, 2, 4, 8, 16, 32, 64) and reserved and nfats == 2 and nfat, "FAT32 BPB")
    fsinfo, backup = u16(b, 48), u16(b, 50)
    require(0 < fsinfo < reserved and 0 < backup < reserved and get(backup*512, 512) == b, "FAT backup BPB")
    info = get(fsinfo*512, 512)
    require(u32(info, 0) == 0x41615252 and u32(info, 484) == 0x61417272
            and u32(info, 508) == 0xaa550000, "FAT FSInfo")
    begin = reserved + nfats * nfat
    clusters = (sectors - begin) // spc
    require(65525 <= clusters < 0x0ffffff5 and (clusters+2)*4 <= nfat*512, "FAT32 geometry")
    table = get(reserved*512, nfat*512)
    require(table == get((reserved+nfat)*512, nfat*512), "FAT copies differ")
    require(u32(table, 0) & 0x0fffffff == 0x0ffffff8 and u32(table, 4) & 0x0fffffff == 0x0fffffff,
            "FAT reserved entries or dirty filesystem")
    taken = set()

    def chain(cluster, size):
        if size == 0:
            require(cluster == 0, "empty FAT entry")
            return b""
        buf = bytearray()
        while True:
            require(2 <= cluster < clusters + 2 and cluster not in taken, "invalid FAT chain")
            taken.add(cluster)
            buf.extend(get((begin + (cluster-2)*spc)*512, spc*512))
            require(len(buf) <= 16*MIB, "oversized FAT chain")
            cluster = u32(table, cluster*4) & 0x0fffffff
            if cluster >= 0x0ffffff8:
                break
        if size is None:
            return buf
        require(len(buf)-spc*512 < size <= len(buf), "FAT chain size")
        return buf[:size]

    directory = chain(root, None)
    entries = set()
    long_name = None
    for pos in range(0, len(directory), 32):
        item = directory[pos:pos+32]
        if not item[0]:
            break
        if item[0] == 229:
            long_name = None
            continue
        if item[11] == 15:
            # sysconfig.txt uses exactly one VFAT long name slot.
            require(item[0] == 0x41 and long_name is None, "unexpected VFAT entry")
            text = item[1:11]+item[14:26]+item[28:32]
            long_name = text.decode("utf-16-le").rstrip("\uffff\0").lower(), item[13]
            continue
        if item[11] & 8:
            continue
        require(not item[11] & 16, "unexpected FAT directory")
        name = (item[:8].rstrip()+b"."+item[8:11].rstrip()).decode("ascii").lower()
        if long_name:
            check = 0
            for num in item[:11]:
                check = (((check & 1) << 7) + (check >> 1) + num) & 255
            name, checksum = long_name
            require(check == checksum and name == "sysconfig.txt", "VFAT alias")
            long_name = None
        require(name not in entries and name in (*LOADERS, "sysconfig.txt"), "unexpected FAT entry")
        entries.add(name)
        data = chain(u16(item, 20) << 16 | u16(item, 26), u32(item, 28))
        if name in LOADERS:
            require(sha(data) == expected[name], "FAT digest " + name)
        else:
            require(data == (Path(__file__).resolve().parents[1]/"rootfs/sysconfig.txt").read_bytes(), "changed sysconfig")
    require(entries == set(LOADERS) | {"sysconfig.txt"} and not long_name, "missing FAT entry")


class Ext4:
    """Read bounded extent-backed files on ordinary ext4."""
    def __init__(self, get, length):
        self.get = get
        sb = get(1024, 1024)
        require(u16(sb, 56) == 0xef53 and u16(sb, 58) == 1, "ext4 magic or state")
        features = u32(sb, 96)
        require(features & 0x40 and not features & (4 | 0x10 | 0x8000) and u32(sb, 24) <= 2, "ext4 features")
        self.bs = 1024 << u32(sb, 24)
        self.count = u32(sb, 4) + (u32(sb, 336) << 32 if features & 128 else 0)
        self.ipg, self.isize = u32(sb, 40), u16(sb, 88)
        self.desc = u16(sb, 254) if features & 128 else 32
        self.gdt = max(2048, self.bs)
        require(self.count * self.bs == length and self.ipg and self.isize in (128, 256, 512)
                and self.desc in (32, 64), "ext4 geometry")

    def inode(self, ino):
        require(ino >= 2, "invalid inode")
        group, index = divmod(ino - 1, self.ipg)
        gd = self.get(self.gdt + group * self.desc, self.desc)
        block = u32(gd, 8) + (u32(gd, 40) << 32 if self.desc == 64 else 0)
        return self.get(block * self.bs + index*self.isize, self.isize)

    def content(self, inode, limit, sparse=False):
        size = u32(inode, 4) + (u32(inode, 108) << 32)
        require(0 < size <= limit and u32(inode, 32) & 0x80000, "ext4 file size or format")
        result = bytearray()
        visited = set()

        def walk(node, level):
            count = u16(node, 2)
            require(u16(node, 0) == 0xf30a and 0 <= level <= 4 and level == u16(node, 6)
                    and 0 < count <= len(node)//12 - 1, "invalid extent node")
            for offset in range(12, 12*(count+1), 12):
                logical = u32(node, offset)*self.bs
                require(len(result) <= logical < size, "invalid or overlapping extents")
                if logical > len(result):
                    require(sparse, "unexpected sparse file")
                    result.extend(bytes(logical-len(result)))
                if level:
                    block = u32(node, offset+4) + (u16(node, offset+8) << 32)
                    require(block not in visited and len(visited) < 4096, "extent index cycle")
                    visited.add(block)
                    walk(self.get(block*self.bs, self.bs), level-1)
                else:
                    length = u16(node, offset+4)
                    block = u32(node, offset+8) + (u16(node, offset+6) << 32)
                    require(0 < length <= 32768 and len(result) + length*self.bs < size + self.bs,
                            "invalid extent length")
                    # One contiguous extent may exceed the bounded reader's maximum.
                    extent_bytes = length * self.bs
                    chunk = 4 * MIB
                    for pos in range(0, extent_bytes, chunk):
                        result.extend(self.get(block*self.bs + pos, min(chunk, extent_bytes - pos)))
        walk(inode[40:100], u16(inode, 46))
        if sparse and len(result) < size:
            result.extend(bytes(size-len(result)))
        require(len(result) >= size, "short extent chain")
        return result[:size]

    def lookup(self, path, directory=False):
        node = self.inode(2)
        for part in path.strip("/").split("/"):
            require(stat.S_ISDIR(u16(node, 0)), "missing parent " + path)
            data = self.content(node, MIB)
            matches = []
            off = 0
            while off < len(data):
                ino, span, slen = struct.unpack_from("<IHB", data, off)
                require(8+slen <= span <= self.bs - off % self.bs and span % 4 == 0 and off+span <= len(data),
                        "ext4 directory entry")
                if ino and data[off+8:off+8+slen] == part.encode():
                    matches.append(ino)
                off += span
            require(len(matches) == 1, "missing or duplicate " + path)
            node = self.inode(matches[0])
            require(u16(node, 2) == u16(node, 24) == u16(node, 120) == u16(node, 122) == 0,
                    "non-root owner " + path)
        require((stat.S_ISDIR if directory else stat.S_ISREG)(u16(node, 0)), "file type " + path)
        return node


def identity(candidate=None):
    if candidate is None:
        return b"SOM_PRODUCT=Core62L\nSOM_STATUS=DEVELOPMENT_UNTESTED\n"
    version, commit = candidate
    require(re.fullmatch(r"V(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)", version),
            "invalid candidate version")
    require(re.fullmatch(r"[a-f0-9]{40}", commit), "invalid source commit")
    return f"SOM_PRODUCT=Core62L\nSOM_VERSION={version}\nSOM_SOURCE_COMMIT={commit}\n".encode("ascii")


def check(file, size, expected, version, candidate=None):
    require(os.fstat(file.fileno()).st_size == size, "raw image length")
    mbr = region(file, 0, size)(0, 512)
    disk = u32(mbr, 440)
    require(mbr[-2:] == b"\x55\xaa" and disk and not any(mbr[478:510]), "MBR signature or extra partition")
    p1, n1, p2, n2 = [u32(mbr, x) for x in (454, 458, 470, 474)]
    require((mbr[446], mbr[450], mbr[462], mbr[466]) == (128, 12, 0, 131), "MBR type or active flag")
    require(p1 >= 2048 and p1 % 2048 == p2 % 2048 == 0 and p1+n1 == p2 and n2 > 0 and
            (p2+n2)*512 == size, "partition boundary")
    fat32(region(file, p1*512, n1*512), p1, n1, expected)
    root = Ext4(region(file, p2*512, n2*512), n2*512)
    for path, digest in expected.items():
        if path.startswith("/"):
            require(sha(root.content(root.lookup(path), 64*MIB, sparse=True)) == digest, "ext4 digest " + path)
    root.lookup("/boot/firmware", True)
    root.lookup("/usr/lib/modules/" + version, True)
    root.content(root.lookup("/usr/lib/modules/" + version + "/modules.dep"), 8*MIB)
    release = root.content(root.lookup("/etc/som-release"), 65536)
    require(release == identity(candidate), "unexpected image version or source commit")
    fstab = root.content(root.lookup("/etc/fstab"), 65536)
    rows = [x.partition(b"#")[0].decode().split() for x in fstab.splitlines()]
    rows = [row for row in rows if row]
    for number, mount, fstype in [(1, "/boot/firmware", "vfat"), (2, "/", "ext4")]:
        found = [row for row in rows if len(row) >= 2 and row[1] == mount]
        require(len(found) == 1 and len(found[0]) == 6 and found[0][0].lower() == f"partuuid={disk:08x}-{number:02d}"
                and found[0][2] == fstype and "ro" not in found[0][3].split(","), "fstab " + mount)
    return f"MBR {disk:08x}, FAT32 {p1}+{n1}, ext4 {p2}+{n2}, Linux {version}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--components", type=Path, required=True)
    parser.add_argument("--image", type=Path)
    parser.add_argument("--size-mib", type=int, default=2048)
    parser.add_argument("--candidate", nargs=2, metavar=("VERSION", "COMMIT"),
                        help="verify the exact candidate identity instead of a development build")
    args = parser.parse_args()
    if args.candidate and not args.image:
        parser.error("--candidate requires --image")
    expected, version = references(args.components)
    if args.image:
        with regular(args.image) as file:
            print("PASS", check(file, args.size_mib*MIB, expected, version, args.candidate))
    else:
        print("PASS components only", version, expected)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, struct.error) as exc:
        print("FAIL", str(exc), file=sys.stderr)
        sys.exit(1)
