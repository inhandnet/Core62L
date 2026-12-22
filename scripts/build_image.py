#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a disk file without mounting or opening a block device. CLI builds are for development."""
import argparse
import datetime
import hashlib
import lzma
import re
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import check_image as w8
from audit_rootfs import audit
need = w8.require
MIB = 1 << 20
DISK = 0x6c310001
EPOCH = 1796083200
NOTICE = "UNTESTED DEVELOPMENT BUILD. DO NOT FLASH OR DISTRIBUTE.\n"


def now():
    return datetime.datetime.now().astimezone().isoformat()


def cmd(*args):
    args = [str(x) for x in args]
    print(now(), args, flush=True)
    result = subprocess.run(args, stderr=subprocess.STDOUT)
    print(now(), "rc", result.returncode, flush=True)
    result.check_returncode()


def digest(path):
    with w8.regular(path) as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def key(s):
    p = PurePosixPath(s)
    need(not p.is_absolute() and ".." not in p.parts and "\n" not in str(p), "invalid path")
    return str(p)


def unpack(archive, tree):
    # Treat the tar as data, never resolve a symlink from the archive on the host.
    meta = {}
    with tarfile.open(fileobj=archive, mode="r:") as t:
        members = {}
        for m in t:
            k = key(m.name)
            need(k not in members and (m.isreg() or m.isdir() or m.issym() or m.islnk()), "unexpected tar entry")
            need((0 <= m.uid < 1000 or m.uid == 65534) and (0 <= m.gid < 1000 or m.gid == 65534) and not m.mode & ~0o7777, "invalid ownership")
            need(not any("xattr" in attr or "acl." in attr for attr in m.pax_headers), "unsupported extended metadata")
            members[k] = m
        need("." in members and members["."].isdir(), "root record required")
        for k,m in members.items():
            for parent in PurePosixPath(k).parents:
                need(str(parent) in members and members[str(parent)].isdir(), "missing or linked parent")
            if m.islnk():
                target = members[key(m.linkname)]
                need(target.isreg() and (m.mode,m.uid,m.gid) == (target.mode,target.uid,target.gid), "hard link source")
        for k,m in sorted(members.items(), key=lambda kv: (kv[1].islnk(), kv[0])):
            dst = tree/k
            if m.isdir():
                dst.mkdir(exist_ok=k==".")
                mode, value = stat.S_IFDIR, None
            elif m.isreg():
                with dst.open("xb") as out:
                    shutil.copyfileobj(t.extractfile(m), out)
                mode, value = stat.S_IFREG, digest(dst)
            elif m.issym():
                dst.symlink_to(m.linkname)
                mode, value = stat.S_IFLNK, m.linkname
            else:
                os.link(tree/key(m.linkname), dst, follow_symlinks=False)
                mode, value = stat.S_IFREG, ("link", key(m.linkname))
            meta[k] = (mode | m.mode, m.uid, m.gid, value)
    for name, data in meta.items():
        if isinstance(data[3], tuple):
            need(data[3][1] != "etc/fstab" and name != "etc/fstab", "linked fstab")
    print(now(), "source entries", len(meta))
    return meta


def kernel_inputs(ci):
    """Bind the selected module paths and kernel settings to the build manifest."""
    sums = w8.component_sums(ci)
    result = {}
    def checked(name):
        data = w8.read(ci / "linux" / name, 64*MIB)
        expected = sums.get("linux/" + name)
        need(expected == w8.sha(data), "kernel input digest " + name)
        return data, expected

    for name in (".config", "include/config/kernel.release", "modules.builtin",
                 "modules.builtin.modinfo", "modules.order"):
        data, checksum = checked(name)
        if name.startswith("modules.builtin"):
            result[name] = checksum
        elif name == "modules.order":
            objects = data.decode("ascii").splitlines()
    need(objects and len(objects) == len(set(objects)), "duplicate or empty module list")
    for obj in objects:
        need(re.fullmatch(r"[A-Za-z0-9_./+-]+[.]o", obj) and key(obj) == obj, "module path")
        name = obj[:-2] + ".ko"
        result["kernel/" + name] = checked(name)[1]
    need({x for x in sums if x.endswith(".ko")} ==
         {"linux/" + x[7:] for x in result if x.startswith("kernel/")}, "module manifest")
    return result


def augment(tree, meta, ci, module_root, version, checksums, candidate=None):
    def directory(k):
        if k == ".":
            return
        directory(str(PurePosixPath(k).parent))
        if k not in meta:
            (tree/k).mkdir()
            meta[k] = (stat.S_IFDIR|0o755, 0, 0, None)
        need(stat.S_ISDIR(meta[k][0]), "unsafe parent " + k)

    def put(k, data):
        directory(str(PurePosixPath(k).parent))
        if k in meta:
            need(k == "etc/fstab" and stat.S_ISREG(meta[k][0]) and (tree/k).stat().st_nlink == 1, "overlay collision " + k)
        with (tree/k).open("wb" if k in meta else "xb") as f:
            f.write(data)
        meta[k] = (stat.S_IFREG|0o644, 0, 0, w8.sha(data))

    put("etc/fstab", f"PARTUUID={DISK:08x}-02 / ext4 defaults 0 1\nPARTUUID={DISK:08x}-01 /boot/firmware vfat nosuid,nodev,noexec,umask=0077 0 2\n".encode())
    put("etc/core62l-release", w8.identity(candidate))
    directory("boot/firmware")
    docs = "usr/share/doc/core62l/"
    for license_file in ["LICENSE", "THIRD-PARTY-NOTICES.md", "LICENSES/LICENSE.ti",
            "board-support/ti-linux-kernel-6.18.38+git-ti-rt/COPYING",
            "board-support/ti-linux-kernel-6.18.38+git-ti-rt/LICENSES/preferred/GPL-2.0",
            "board-support/ti-linux-kernel-6.18.38+git-ti-rt/LICENSES/exceptions/Linux-syscall-note",
            "board-support/ti-u-boot-2026.01+git/Licenses/gpl-2.0.txt",
            "board-support/optee-os-4.10.0+git/LICENSE",
            "board-support/trusted-firmware-a-2.15+git/docs/license.rst"]:
        put(docs + license_file, w8.read(ROOT / license_file, MIB))
    for p in sorted((ROOT/"board-support/ti-u-boot-2026.01+git/Licenses").iterdir()):
        if p.name != "gpl-2.0.txt":
            put(docs + p.relative_to(ROOT).as_posix(), w8.read(p,MIB))
    put(docs + "packages.tsv", Path("packages.tsv").read_bytes())
    overlay(tree, meta, directory)

    for src, dst in w8.FILES.items():
        if dst.startswith("/"):
            put(dst[1:], w8.read(ci/src, 64*MIB))
    base = module_root / version
    need(base.is_dir() and not base.is_symlink(), "modules directory")
    modules = set()
    for p in sorted(base.rglob("*")):
        rel = p.relative_to(base).as_posix()
        dest = "usr/lib/modules/" + version + "/" + rel
        need(not p.is_symlink(), "unexpected module symlink")
        if p.is_dir():
            directory(dest)
        else:
            with w8.regular(p) as f:
                data = f.read(64*MIB+1)
            need(len(data) <= 64*MIB, "module size")
            if rel.endswith(".ko") or rel in checksums:
                need(checksums.get(rel) == w8.sha(data), "staged module digest " + rel)
            if rel.endswith(".ko"):
                need(data[:4] == b"\x7fELF" and w8.u16(data, 18) == 183 and b"vermagic="+version.encode()+b" " in data, "module type or version")
                modules.add(rel)
            put(dest, data)
    need(modules | {"modules.builtin", "modules.builtin.modinfo"} == set(checksums)
         and all((base / name).is_file() for name in checksums), "missing staged modules")
    deps = w8.read(base/"modules.dep", 8*MIB).decode().splitlines()
    need(modules and modules == {line.split(":")[0] for line in deps} and len(deps)==len(modules), "module inventory")
    need(all(set(line.split(":",1)[1].split()) <= modules for line in deps), "missing dependency")
    print(now(), "AArch64 modules and dependencies", len(modules))
    return len(modules)


def verify_file_size(name, node, expected):
    # Compare with the staged file before allocating a buffer from on-disk metadata.
    size = w8.u32(node, 4) + (w8.u32(node, 108) << 32)
    limit = (80 if name == "usr/sbin/dockerd" else 64) * MIB
    need(size == expected and size <= limit, "ext4 file length " + name)
    return size


def verify_ext(path, meta, tree, repair=False):
    repairs, owners, links = [], set(), []
    with w8.regular(path) as fp:
        size = os.fstat(fp.fileno()).st_size
        root = w8.Ext4(w8.region(fp, 0, size), size)
        paths = {".": 2}
        for k in sorted(meta):
            need(k in paths, "missing ext4 entry " + k)
            expected, uid, gid, content = meta[k]
            ino = paths[k]
            node = root.inode(ino)
            mode = w8.u16(node,0)
            need(stat.S_IFMT(mode) == stat.S_IFMT(expected), "entry type " + k)
            owners.add((uid,gid))
            current = [mode, w8.u16(node,2)+(w8.u16(node,120)<<16), w8.u16(node,24)+(w8.u16(node,122)<<16)]
            for name, old, new in zip(("mode","uid","gid"),current,(expected,uid,gid)):
                if old != new:
                    need(repair, "metadata mismatch " + k + " " + name)
                    repairs.append(f"set_inode_field <{ino}> {name} {new}")
            if stat.S_ISDIR(mode):
                data = root.content(node, 8*MIB)
                pos = 0
                while pos < len(data):
                    number, span, slen = struct.unpack_from("<IHB", data,pos)
                    need(span>=8+slen and span<=root.bs-pos%root.bs and span%4==0, "bad directory record")
                    name = os.fsdecode(bytes(data[pos+8:pos+8+slen]))
                    if number and name not in (".","..") and not (k=="." and name=="lost+found"):
                        child = str(PurePosixPath(k)/name)
                        need(child in meta and child not in paths, "unexpected ext4 entry " + child)
                        paths[child] = number
                    pos += span
            elif not repair:
                length = w8.u32(node, 4)
                if stat.S_ISLNK(mode):
                    target = node[40:40+length] if length < 60 else root.content(node,4096)
                    need(bytes(target) == os.fsencode(content), "link target " + k)
                elif isinstance(content,tuple):
                    links.append((k, content[1]))
                else:
                    length = verify_file_size(k, node, (tree/k).lstat().st_size)
                    data = root.content(node,length,sparse=True) if length else b""
                    need(w8.sha(data) == content, "content mismatch " + k)
    if repair:
        if repairs:
            Path("metadata.cmd").write_text("\n".join(repairs)+"\n")
            cmd("debugfs", "-w", "-f", "metadata.cmd", path)
        print(now(), "metadata adjustments", len(repairs))
    else:
        need(all(paths[a]==paths[b] for a,b in links), "broken hard link")
        print(now(), "PASS ext4 source comparison", len(paths), "owner pairs",len(owners),
              "symlinks",sum(stat.S_ISLNK(x[0]) for x in meta.values()), "hardlinks",len(links))

def filesystem(tree, meta, blocks):
    path = Path("root.part")
    for k in meta:
        if not stat.S_ISLNK(meta[k][0]):
            os.chmod(tree/k, (meta[k][0] & 0o777) | (0o700 if stat.S_ISDIR(meta[k][0]) else 0o400))
        os.utime(tree/k, (EPOCH,EPOCH), follow_symlinks=False)
    with path.open("xb") as f:
        f.truncate(blocks*MIB)
    cmd("fakeroot", "--", "mkfs.ext4", "-q", "-b", "4096", "-L", "rootfs",
        "-U", "6c310001-0deb-4eb1-8a00-000000000002", "-E", "root_owner=0:0,lazy_itable_init=0,lazy_journal_init=0",
        "-d", str(tree), str(path))
    verify_ext(path, meta, tree, repair=True)
    cmd("e2fsck", "-fn", path)
    verify_ext(path, meta, tree)


def fixture():
    import io
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer,mode="w") as t:
        for name, typ, mode, owner, group, link in [
            (".",tarfile.DIRTYPE,0o755,0,0,""),
            ("bin",tarfile.DIRTYPE,0o2750,123,123,""),
            ("bin/foo",tarfile.REGTYPE,0o4755,0,51,""),
            ("bin/hard",tarfile.LNKTYPE,0o4755,0,51,"bin/foo"),
            ("bin/link",tarfile.SYMTYPE,0o777,22,33,"/bin/foo"),
            ("bin/long",tarfile.SYMTYPE,0o777,0,0,"../"*30+"foo")]:
            m = tarfile.TarInfo(name)
            m.mode, m.uid, m.gid, m.type, m.linkname = mode, owner, group, typ, link
            m.size = 5 if typ == tarfile.REGTYPE else 0
            t.addfile(m, io.BytesIO(b"hello"))
    buffer.seek(0)
    with tempfile.TemporaryDirectory(dir=".") as d:
        tree = Path(d)
        meta = unpack(buffer,tree)
        filesystem(tree,meta,40)
    print(now(), "PASS synthetic owners, hardlink, symlinks and permission bits")


def combine(raw):
    mbr = bytearray(512)
    mbr[510:] = b"\x55\xaa"
    struct.pack_into("<I", mbr, 440, DISK)
    struct.pack_into("<B3xB3xII", mbr, 446, 128, 12, 2048, 64*2048)
    struct.pack_into("<B3xB3xII", mbr, 462, 0, 131, 65*2048, 1983*2048)
    zero = bytes(MIB)
    with raw.open("xb") as image:
        image.write(mbr)
        image.seek(MIB)
        for part in ("fat.part","root.part"):
            with w8.regular(part) as f:
                while chunk := f.read(MIB):
                    if chunk == zero:
                        image.seek(MIB, 1)
                    else:
                        image.write(chunk)
        need(image.tell() == 2048*MIB, "length")
        image.truncate()


def target_links():
    """Only create these links inside a private staging tree."""
    return {
        "etc/systemd/system/sshd-keygen.service": "/dev/null",
        "etc/resolv.conf": "/run/systemd/resolve/stub-resolv.conf",
        "etc/systemd/system/multi-user.target.wants/systemd-networkd.service":
            "/usr/lib/systemd/system/systemd-networkd.service",
    }


def install_links(tree, meta, directory):
    for name, target in target_links().items():
        directory(str(PurePosixPath(name).parent))
        dst = tree / name
        if name == "etc/resolv.conf":
            need(name in meta and stat.S_ISREG(meta[name][0]) and dst.lstat().st_nlink == 1
                 and dst.lstat().st_size == 0, "expected empty resolver file")
            dst.unlink()
        dst.symlink_to(target)
        meta[name] = (stat.S_IFLNK | 0o777, 0, 0, target)


WATCHDOG = "etc/systemd/system.conf.d/60-core62l-watchdog.conf"


def overlay(tree, meta, directory):
    replacements = {"etc/security/faillock.conf", "etc/pam.d/common-auth",
                    "etc/pam.d/common-password"}
    links = {"etc/systemd/system/default.target": "core62l-enroll.target"}
    required = {WATCHDOG, "etc/systemd/system/core62l-enroll.target", "etc/systemd/system/core62l-enroll.service",
                "etc/systemd/system/core62l-handover.service",
                "etc/systemd/system/core62l-grow.service", "usr/local/sbin/core62l-enroll",
                "usr/lib/core62l/grow.py", "etc/ssh/sshd_config.d/00-core62l.conf",
                "etc/systemd/network/10-core62l-primary.network",
                "etc/systemd/network/11-core62l-direct.network"}
    required.update(f"etc/systemd/system/{unit}.d/50-core62l.conf"
                    for unit in ("docker.socket", "docker.service", "containerd.service"))
    installed = set()
    for layer in ("board", "enroll"):
        src = ROOT / "rootfs" / layer
        need(not src.is_symlink() and src.is_dir(), "missing board files")
        for path in sorted(src.rglob("*")):
            name = path.relative_to(src).as_posix()
            mode = path.lstat().st_mode
            if stat.S_ISDIR(mode):
                continue
            need(name not in installed, "duplicate overlay")
            directory(str(PurePosixPath(name).parent))
            dst = tree / name
            if name in meta:
                need(name in replacements and stat.S_ISREG(meta[name][0]) and dst.lstat().st_nlink == 1,
                     "unexpected replacement " + name)
                dst.unlink()
            if name in links:
                target = links[name]
                need(stat.S_ISLNK(mode) and os.readlink(path) == target, "incorrect system link " + name)
                dst.symlink_to(target)
                meta[name] = (stat.S_IFLNK | 0o777, 0, 0, target)
            else:
                need(stat.S_ISREG(mode) and name.startswith(("etc/", "usr/")), "unexpected file " + name)
                data = w8.read(path, MIB)
                need(b"SPDX-License-Identifier: Apache-2.0" in data and b"\0" not in data,
                     "unexpected board file " + name)
                if name == WATCHDOG:
                    settings = [row for row in data.split(b"\n") if row and not row.startswith(b"#")]
                    need(settings == [b"[Manager]", b"RuntimeWatchdogSec=30s", b"RebootWatchdogSec=off"]
                         and b"\\\n" not in data, "invalid watchdog configuration")
                with dst.open("xb") as out:
                    out.write(data)
                access = 0o755 if mode & 0o100 else 0o644
                meta[name] = (stat.S_IFREG | access, 0, 0, w8.sha(data))
            installed.add(name)
    need(required | set(links) | replacements <= installed, "incomplete first-boot configuration")
    need(meta["usr/local/sbin/core62l-enroll"][0] & 0o111, "enrollment not executable")
    install_links(tree, meta, directory)
    print(now(), "enrollment, SD growth and network overlay", len(installed) + len(target_links()))


def read_input(path, target):
    cfg = json.loads((ROOT / "rootfs/input.lock").read_bytes())
    need(path.name == cfg["file"], "input filename")
    with w8.regular(path) as stream:
        need(os.fstat(stream.fileno()).st_size == cfg["bytes"] and
             hashlib.file_digest(stream, "sha256").hexdigest() == cfg["sha256"], "rootfs digest")
        stream.seek(0)
        size = 0
        with lzma.open(stream) as src:
            while chunk := src.read(MIB):
                size += len(chunk)
                need(size <= cfg["tar_bytes"], "unexpected archive size")
                target.write(chunk)
    target.seek(0)
    need(size == cfg["tar_bytes"] and hashlib.file_digest(target,"sha256").hexdigest() == cfg["tar_sha256"],
         "unpacked rootfs digest")
    target.seek(0)
    with tarfile.open(fileobj=target, mode="r:") as tar:
        manifest = audit(tar).encode()
    need(w8.sha(manifest) == cfg["packages_sha256"], "package inventory")
    Path("packages.tsv").write_bytes(manifest)
    target.seek(0)
    return cfg


def build(ci, source, candidate=None):
    cmd("/usr/bin/python3", "-IB", HERE / "check_memory.py", ci)
    expected, version = w8.references(ci)
    need(re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+-core62l", version), "kernel version")
    checksums = kernel_inputs(ci)
    configs = set((ci/"linux/.config").read_text().splitlines())
    for flag in ("MMC_BLOCK","MMC_SDHCI_AM654","EXT4_FS","MSDOS_PARTITION","VFAT_FS",
                 "DEVTMPFS_MOUNT","SERIAL_8250_OMAP","NLS_CODEPAGE_437","NLS_ISO8859_1"):
        need("CONFIG_" + flag + "=y" in configs, "boot driver " + flag)
    with tempfile.TemporaryFile(dir=".") as archive, tempfile.TemporaryDirectory(dir=".") as d:
        cfg = read_input(source, archive)
        cmd("bash", HERE/"stage-modules.sh", ci/"linux", Path.cwd()/"modules")
        tree = Path(d)
        meta = unpack(archive, tree)
        count = augment(tree, meta, ci, Path("modules/usr/lib/modules"),version,checksums,candidate)
        need(count == len((ci/"linux/modules.order").read_text().splitlines()), "module count")
        logical = hashlib.sha256(json.dumps(meta,sort_keys=True).encode()).hexdigest()
        print(now(), "logical content SHA256", logical, flush=True)
        filesystem(tree,meta,1983)
    Path("sysconfig.txt").write_bytes(w8.read(ROOT/"rootfs/sysconfig.txt",16384))
    os.utime("sysconfig.txt", (EPOCH,EPOCH))
    cmd("mkfs.vfat", "--invariant", "-F", "32", "-h", "2048", "-i", "6C310001",
        "-n", "BOOT", "-C", "fat.part", "65536")
    cmd("mcopy", "-m", "-i", "fat.part", *(ci/"boot"/f for f in w8.LOADERS), "sysconfig.txt", "::")
    cmd("fsck.fat", "-n", "fat.part")
    label = candidate[0] if candidate else "development"
    raw = Path(f"core62l-{label}.img")
    combine(raw)
    cmd(sys.executable, "-I", "-B", HERE/"check_image.py", "--components", ci, "--image", raw,
        *(["--candidate", *candidate] if candidate else []))
    with w8.regular(raw) as file:
        file.seek(MIB)
        for part in ("fat.part","root.part"):
            with w8.regular(part) as f:
                while data := f.read(MIB):
                    need(data == file.read(len(data)), "partition copy mismatch")
    cmd("xz", "--threads=2", "-3", "--check=crc64", "--keep", raw)
    compressed = raw.with_suffix(".img.xz")
    raw_hash = digest(raw)
    with lzma.open(compressed) as stream:
        need(hashlib.file_digest(stream,"sha256").hexdigest()==raw_hash, "decoded image mismatch")
    warning = "Pending board tests and release approval." if candidate else NOTICE.strip()
    report = {"warning": warning, "version":version, "files":len(meta), "modules":count,
              "component_manifest_sha256":digest(ci/"components.sha256"),
              "logical_sha256":logical, "components":expected, "rootfs":cfg,
              "sha256":{str(raw):raw_hash,str(compressed):digest(compressed)},
              "bytes":compressed.stat().st_size, "uncompressedBytes":raw.stat().st_size,
              "imageStructure":True, "hardwareBootTest":False}
    if candidate:
        report.update(candidate=candidate[0], sourceCommit=candidate[1])
    Path("verified.json").write_text(json.dumps(report,indent=2)+"\n")
    print(now(), "PASS image structure", report)


def assemble(components, rootfs, output, candidate=None):
    need(os.getuid()!=0 and os.geteuid()!=0, "unprivileged user only")
    w8.identity(candidate)
    ci = components.resolve(strict=True)
    source = rootfs.absolute()
    os.umask(0o077)
    output.mkdir(mode=0o700)
    os.chdir(output)
    os.environ.update(TMPDIR=str(Path.cwd()), TZ="UTC", LC_ALL="C.UTF-8",
                      PATH="/usr/bin:/bin:/usr/sbin:/sbin")
    if candidate is None:
        Path("DO-NOT-FLASH.txt").write_text(NOTICE)
    else:
        Path("PENDING-VALIDATION.txt").write_text(
            "Candidate only. Board tests require authorization. Do not distribute.\n")
    build(ci, source, candidate)


def main():
    parser = argparse.ArgumentParser(description=NOTICE)
    parser.add_argument("--components", type=Path, required=True)
    parser.add_argument("--rootfs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    assemble(args.components, args.rootfs, args.output)


if __name__ == "__main__":
    main()
