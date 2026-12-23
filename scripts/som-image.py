#!/usr/bin/env python3
"""Core62L signed FIT, initial disk image and SDFLASH card builder (no block-device writes).

Partition offsets come from layout/layout.toml (single source; the U-Boot
board header is generated from it by layout/gen.py). The initial image contains
only loader in the primary GPT; startup expands it on the actual boot medium.
"""

import argparse
import hashlib
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import tempfile
import tomllib
import uuid

SDK = Path(__file__).resolve().parents[1]
UBOOT = SDK / "board-support/ti-u-boot-2026.01+git"
MIB = 1024 * 1024
with open(SDK / "layout/layout.toml", "rb") as _f:
    _LAYOUT = tomllib.load(_f)
ENV_SIZE = _LAYOUT["image"]["env_size"]
DISK_GUID = _LAYOUT["image"]["disk_guid"]
# Factory bootctl (framework 4.4): slot A confirmed, slot B empty, no requests.
FACTORY_BOOTCTL = dict(_LAYOUT["factory"])


def run(*args, **kwargs):
    subprocess.run([str(arg) for arg in args], check=True, **kwargs)


def partition_layout():
    entries = [(n, s, z, k) for n, (s, z, k) in _LAYOUT["partitions"].items()]
    if len(entries) != 8:
        raise ValueError("layout/layout.toml must define 8 partitions")
    layout = {name: (int(start) * MIB, int(size) * MIB) for name, start, size, _ in entries}
    # Partitions must be contiguous; only the last one (size 0) extends to the end.
    end = MIB
    for name, (start, size) in layout.items():
        if start != end or (size == 0) != (name == entries[-1][0]):
            raise ValueError(f"partition layout is not contiguous at {name}")
        end = start + size
    return layout


def raw_areas():
    """Byte offsets of bootctl and devcred before loader (outside GPT)."""
    raw = _LAYOUT["raw"]
    return {
        "BOOTCTL_OFFSET": raw["bootctl_offset"],
        "BOOTCTL_OFFSET_REDUND": raw["bootctl_offset_redund"],
        "DEVCRED_OFFSET": raw["devcred_offset"],
        "DEVCRED_SIZE": raw["devcred_size"],
    }


def regular_input(path, maximum=None):
    path = path.resolve(strict=True)
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"not a nonempty regular file: {path}")
    if maximum and path.stat().st_size > maximum:
        raise ValueError(f"input exceeds {maximum} bytes: {path}")
    return path


def new_output(path):
    if path.exists() or path.is_symlink():
        raise ValueError(f"output already exists (choose a new path): {path}")
    path.parent.mkdir(parents=True, exist_ok=True)


def copy_at(destination, source, offset):
    destination.seek(offset)
    with source.open("rb") as stream:
        shutil.copyfileobj(stream, destination, 1024 * 1024)


def empty_cpio(path):
    # A valid empty newc archive, used only for the U-Boot development stage.
    name = b"TRAILER!!!\0"
    fields = [0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, len(name), 0]
    archive = b"070701" + b"".join(f"{field:08x}".encode() for field in fields) + name
    path.write_bytes(archive + bytes((-len(archive)) % 512))


def fit_description(boards, version, label, default="conf-evm"):
    dt_nodes = []
    configs = []
    for board in boards:
        dt_nodes.append(f'''
        fdt-{board} {{
            description = "Core62L {board}";
            data = /incbin/("{board}.dtb");
            type = "flat_dt"; arch = "arm64"; compression = "none";
            load = <0x84f00000>;
            hash {{ algo = "sha512"; }};
        }};''')
        configs.append(f'''
        conf-{board} {{
            description = "Core62L {board}";
            kernel = "kernel"; fdt = "fdt-{board}"; ramdisk = "ramdisk";
            signature {{
                algo = "sha512,rsa4096";
                key-name-hint = "{label}";
                sign-images = "kernel", "fdt", "ramdisk";
            }};
        }};''')
    return f'''/dts-v1/;
/ {{
    description = "Core62L {version}";
    #address-cells = <1>;
    images {{
        kernel {{
            description = "Linux"; data = /incbin/("Image.lz4");
            type = "kernel"; arch = "arm64"; os = "linux"; compression = "lz4";
            load = <0x82400000>; entry = <0x82400000>;
            hash {{ algo = "sha512"; }};
        }};
        ramdisk {{
            description = "initramfs"; data = /incbin/("initramfs.cpio");
            type = "ramdisk"; arch = "arm64"; os = "linux"; compression = "none";
            load = <0x84000000>;
            hash {{ algo = "sha512"; }};
        }};
        {''.join(dt_nodes)}
    }};
    configurations {{
        default = "{default}";
        {''.join(configs)}
    }};
}};
'''


def build_fit(args):
    kernel = regular_input(args.kernel, 0x84000000 - 0x82400000)
    control_dtb = regular_input(args.control_dtb)
    boards = {}
    for item in args.dtb:
        board, path = item.split("=", 1)
        if board != "evm" or board in boards:
            raise ValueError(f"invalid or repeated carrier: {board}")
        boards[board] = regular_input(Path(path), MIB)
    if "evm" not in boards:
        raise ValueError("--dtb evm=FILE is required")
    if not re.fullmatch(r"[a-zA-Z0-9._+-]+", args.version) or "dirty" in args.version:
        raise ValueError("version must be a clean version identifier")
    initramfs = regular_input(args.initramfs, 0x84f00000 - 0x84000000) if args.initramfs else None
    new_output(args.output)
    with tempfile.TemporaryDirectory(prefix="som-fit-") as work:
        work = Path(work)
        # U-Boot ulz4fn() requires a standard frame with independent blocks.
        # The legacy format (-l), used by the Linux decompressor, is rejected.
        run("lz4", "-z", "-BI", "-9", "-f", kernel, work / "Image.lz4")
        for board, path in boards.items():
            shutil.copyfile(path, work / f"{board}.dtb")
        if initramfs:
            shutil.copyfile(initramfs, work / "initramfs.cpio")
        else:
            print("Creating test FIT with empty initramfs; rootfs boot is not implemented by this archive.")
            empty_cpio(work / "initramfs.cpio")
        (work / "kernel.its").write_text(fit_description(boards, args.version, args.key_name))
        shutil.copyfile(control_dtb, work / "u-boot.dtb")
        run(args.mkimage.resolve(), "-r", "-f", "kernel.its", "-k", args.keys.resolve(),
            "-K", "u-boot.dtb", "fitImage", cwd=work)
        regular_input(work / "fitImage", partition_layout()["boot_a"][1])
        shutil.copyfile(work / "fitImage", args.output)
        # Replace only after signing succeeds. The caller must repack loader.
        shutil.copyfile(work / "u-boot.dtb", control_dtb)
    print(f"FIT: {args.output}; repack and re-sign loader using {control_dtb}")


def initial_environment(work, mkenvimage, provision=False):
    values = FACTORY_BOOTCTL.copy()
    allowed = re.findall(r"\b([A-Z_]+):[sd]w\b", _LAYOUT["image"]["bootctl_writable"])
    if set(allowed) != set(FACTORY_BOOTCTL):
        raise ValueError("factory bootctl does not match writable list")
    for line in (UBOOT / "board/ti/am62lx/som-ab.env").read_text().splitlines():
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        if key not in allowed:
            continue
        # U-Boot must detect missing slot state, so it has no built-in default.
        if key.startswith("BOOT_"):
            raise ValueError(f"{key} must not have a built-in default")
        if value != FACTORY_BOOTCTL[key]:
            raise ValueError(f"{key} built-in default differs from factory value")
    if provision:
        values["EFUSE_REQ"] = "2"
    source = work / "bootctl.txt"
    source.write_text("".join(f"{key}={values[key]}\n" for key in allowed))
    image = work / "bootctl.env"
    run(mkenvimage.resolve(), "-r", "-s", hex(ENV_SIZE), "-o", image, source)
    return image


def loader_filesystem(work, images, size):
    image = work / "loader.fat"
    with image.open("xb") as stream:
        stream.truncate(size)
    run("mkfs.vfat", "-a", "-F", "16", "-n", "LOADER", image)
    for name in ("tiboot3.bin", "tispl.bin", "u-boot.img"):
        source = regular_input(images / name, 2_000_000 if name != "u-boot.img" else None)
        run("mcopy", "-i", image, source, f"::{name}")
    return image


def build_image(args):
    layout = partition_layout()
    fit = regular_input(args.fit, layout["boot_a"][1])
    rootfs = regular_input(args.rootfs, layout["rootfs_a"][1]) if args.rootfs else None
    new_output(args.output)
    # Keep the full rootfs A slot in the sparse image. No backup GPT is copied
    # into its tail (which may hold dm-verity hashes).
    length = layout["rootfs_a"][0] + layout["rootfs_a"][1]
    with tempfile.TemporaryDirectory(prefix="som-image-") as work:
        work = Path(work)
        loader = loader_filesystem(work, args.loader_dir, layout["loader"][1])
        if args.factory:
            blob = regular_input(args.factory, 12*1024)
            run("mcopy", "-i", loader, blob, "::EFUSE.BIN")
        environment = initial_environment(work, args.mkenvimage, bool(args.factory))
        table = work / "gpt.img"
        with table.open("xb") as stream:
            stream.truncate(length)
        start, size = layout["loader"]
        run("sgdisk", "--clear", f"--disk-guid={DISK_GUID}",
            f"--new=1:{start // 512}:{(start + size) // 512 - 1}",
            "--typecode=1:ef00", "--change-name=1:loader", "--attributes=1:set:2",
            f"--partition-guid=1:{uuid.UUID(int=uuid.UUID(DISK_GUID).int + 1)}", table)
        with args.output.open("xb") as output:
            output.truncate(length)
            with table.open("rb") as stream:
                output.write(stream.read(34 * 512))
            copy_at(output, loader, layout["loader"][0])
            # Leave unused raw space zero-filled.
            raw = raw_areas()
            for key in ("BOOTCTL_OFFSET", "BOOTCTL_OFFSET_REDUND"):
                copy_at(output, environment, raw[key])
            copy_at(output, fit, layout["boot_a"][0])
            if rootfs:
                copy_at(output, rootfs, layout["rootfs_a"][0])
            output.flush()
            os.fsync(output.fileno())
    print(f"Image: {args.output} ({length // MIB} MiB, sparse); bootctl: slot A confirmed, slot B empty")
    if not rootfs:
        print("Test image has no rootfs; supply --rootfs for a system image.")


def sha256(path, start=0, end=None):
    """sha256 of the file, or of the byte range [start, end)."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        stream.seek(start)
        left = None if end is None else end - start
        while left is None or left > 0:
            block = stream.read(MIB if left is None else min(MIB, left))
            if not block:
                break
            digest.update(block)
            if left is not None:
                left -= len(block)
    return digest.hexdigest()


def mbr_fat32(start, sectors):
    """MBR with a single bootable FAT32 (LBA) partition; the ROM boots its first FAT partition."""
    mbr = bytearray(512)
    struct.pack_into("<I", mbr, 440, 0x616D3632)  # disk signature
    entry = bytes([0x80, 0xFE, 0xFF, 0xFF, 0x0C, 0xFE, 0xFF, 0xFF])
    mbr[446:454] = entry
    struct.pack_into("<II", mbr, 454, start, sectors)
    mbr[510:512] = b"\x55\xaa"
    return bytes(mbr)


def legacy_marker_digest(prefix):
    """Bind a migration card to one extra loader flag without shipping its name."""
    if prefix is None:
        return ""
    if prefix == "som" or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", prefix):
        raise ValueError("invalid alternative flasher prefix")
    return hashlib.sha256(f"{prefix}.flasher=1".encode("ascii")).hexdigest()


def build_sdflash(args):
    """SDFLASH card: MBR + one FAT32 partition with the loader, flasher.itb and the
    xz-compressed BURN image. flasher.itb (conf-core: kernel, core-only DTB, flasher
    initramfs carrying the expected checksums) is signed with the kernel FIT key; its
    public key is already in U-Boot, so the loader is not repacked."""
    layout = partition_layout()
    marker = legacy_marker_digest(args.legacy_flasher_prefix)
    burn = regular_input(args.burn)
    length = burn.stat().st_size
    if length % MIB:
        raise ValueError(f"BURN image size is not a multiple of 1 MiB: {burn}")
    if not re.fullmatch(r"[a-zA-Z0-9._+-]+", args.version) or "dirty" in args.version:
        raise ValueError("version must be a clean version identifier")
    kernel = regular_input(args.kernel, 0x84000000 - 0x82400000)
    core_dtb = regular_input(args.core_dtb, MIB)
    data_starts = " ".join(str(layout[name][0] // MIB) for name in ("audit", "persist", "userdata"))
    # The head (GPT, raw areas, loader) makes the eMMC bootable; the flasher writes
    # it last, after the rest is written and verified (security.md C1.3).
    head = layout["boot_a"][0]
    new_output(args.output)
    with tempfile.TemporaryDirectory(prefix="som-sdflash-") as work:
        work = Path(work)
        image = work / f"{burn.name}.xz"
        with image.open("xb") as stream:
            run("xz", "-T4", "-6", "-c", burn, stdout=stream)
        conf = work / "sdflash.conf"
        conf.write_text(f'VERSION={args.version}\nIMAGE={image.name}\n'
                        f'LEGACY_MARKER_SHA256={marker}\n'
                        f'IMAGE_XZ_SHA256={sha256(image)}\nIMAGE_SIZE={length}\n'
                        f'HEAD_MIB={head // MIB}\nHEAD_SHA256={sha256(burn, 0, head)}\n'
                        f'BODY_SHA256={sha256(burn, head)}\nDATA_STARTS_MIB="{data_starts}"\n')
        run(SDK / "filesystem/flasher/build.sh", args.base_tar.resolve(), conf, work / "initramfs.cpio")
        regular_input(work / "initramfs.cpio", 0x84f00000 - 0x84000000)
        run("lz4", "-z", "-BI", "-9", "-f", kernel, work / "Image.lz4")
        shutil.copyfile(core_dtb, work / "core.dtb")
        (work / "flasher.its").write_text(
            fit_description({"core": core_dtb}, f"SDFLASH {args.version}", args.key_name, "conf-core"))
        run(args.mkimage.resolve(), "-r", "-f", "flasher.its", "-k", args.keys.resolve(),
            "flasher.itb", cwd=work)
        files = [regular_input(args.loader_dir / name, 2_000_000) for name in ("tiboot3.bin", "tispl.bin")]
        files += [regular_input(args.loader_dir / "u-boot.img"), work / "flasher.itb", image]
        # Customers edit this file on their computer before they use the card.
        files += [regular_input(SDK / "rootfs/sysconfig.txt", 16384)]
        content = sum(path.stat().st_size for path in files)
        fat_size = max(64 * MIB, (content + content // 20 + 8 * MIB + MIB - 1) // MIB * MIB)
        fat = work / "sdflash.fat"
        with fat.open("xb") as stream:
            stream.truncate(fat_size)
        run("mkfs.vfat", "-a", "-F", "32", "-n", "SDFLASH", fat)
        for path in files:
            run("mcopy", "-i", fat, path, f"::{path.name}")
        with args.output.open("xb") as output:
            output.truncate(MIB + fat_size)
            output.write(mbr_fat32(MIB // 512, fat_size // 512))
            copy_at(output, fat, MIB)
            output.flush()
            os.fsync(output.fileno())
    print(f"SDFLASH: {args.output} ({(MIB + fat_size) // MIB} MiB); writes {burn.name} to the eMMC")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    fit = commands.add_parser("fit", help="sign raw kernel FIT and inject its public key")
    fit.add_argument("--kernel", type=Path, required=True)
    fit.add_argument("--dtb", action="append", required=True, metavar="BOARD=FILE")
    ramdisk = fit.add_mutually_exclusive_group(required=True)
    ramdisk.add_argument("--initramfs", type=Path)
    ramdisk.add_argument("--empty-initramfs", action="store_true", help="U-Boot testing only")
    fit.add_argument("--control-dtb", type=Path, required=True)
    fit.add_argument("--keys", type=Path, required=True)
    fit.add_argument("--mkimage", type=Path, required=True)
    fit.add_argument("--version", default="0.1.0")
    fit.add_argument("--output", type=Path, required=True)
    fit.set_defaults(function=build_fit)
    image = commands.add_parser("image", help="create initial eMMC disk image")
    image.add_argument("--loader-dir", type=Path, required=True)
    image.add_argument("--fit", type=Path, required=True)
    image.add_argument("--rootfs", type=Path, help="prebuilt rootfs plus verity hash tree")
    image.add_argument("--mkenvimage", type=Path, required=True)
    image.add_argument("--output", type=Path, required=True)
    image.add_argument("--factory", type=Path, help="validated factory provisioning record")
    image.set_defaults(function=build_image)
    sdflash = commands.add_parser("sdflash", help="create the SDFLASH card that writes a BURN image to eMMC")
    sdflash.add_argument("--loader-dir", type=Path, required=True)
    sdflash.add_argument("--burn", type=Path, required=True)
    sdflash.add_argument("--kernel", type=Path, required=True)
    sdflash.add_argument("--legacy-flasher-prefix", help="also accept this legacy loader's exact .flasher=1 flag")
    sdflash.add_argument("--core-dtb", type=Path, required=True)
    sdflash.add_argument("--base-tar", type=Path, required=True, help="rootfs base package (busybox-static)")
    sdflash.add_argument("--keys", type=Path, required=True)
    sdflash.add_argument("--mkimage", type=Path, required=True)
    sdflash.add_argument("--version", required=True)
    sdflash.add_argument("--output", type=Path, required=True)
    sdflash.set_defaults(function=build_sdflash)
    for command in (fit, sdflash):
        command.add_argument("--key-name", choices=("custMpk", "som"), required=True)
    args = parser.parse_args()
    try:
        args.function(args)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.exit(1, f"som-image: {exc}\n")


if __name__ == "__main__":
    main()
