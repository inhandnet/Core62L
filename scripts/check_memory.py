#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Cross-check the 1 GiB configuration in the generated boot and OS artifacts."""
import hashlib
from pathlib import Path
import re
import struct
import subprocess
import sys

from elftools.elf.elffile import ELFFile

BASE, SIZE = 0x80000000, 0x40000000
DDR = Path("plat/ti/k3low/common/drivers/k3-ddrss")
NAME = "core62l_ddr4_1gb_800"


def need(value, reason):
    if not value:
        raise ValueError(reason)


def check_tee(path):
    with path.open("rb") as f:
        elf = ELFFile(f)
        need(elf["e_machine"] == "EM_AARCH64" and elf.little_endian and elf.elfclass == 64
             and elf["e_entry"] == 0x80200000, "BL32 target")
        banks = []
        for s in elf.get_section_by_name(".symtab").iter_symbols():
            if s.name.endswith("phys_ddr_overall") and s["st_size"]:
                need(s["st_size"] == 32, "unknown OP-TEE DDR descriptor layout")
                section = elf.get_section(s["st_shndx"])
                offset = s["st_value"] - section["sh_addr"]
                need(0 <= offset <= section.data_size - 32, "DDR descriptor offset")
                banks.append(struct.unpack_from("<QQ", section.data(), offset + 16))
        need(banks == [(BASE, SIZE)], "unexpected OP-TEE DDR banks")
        loads = [p for p in elf.iter_segments() if p["p_type"] == "PT_LOAD"]
        need(loads and all(0x80200000 <= p["p_paddr"] < p["p_paddr"] + p["p_memsz"]
                          <= 0x80600000 for p in loads), "BL32 load range")


def check_dt(tree):
    def get(node, key, fmt="s"):
        return subprocess.check_output(["fdtget", "-t", fmt, tree, node, key], text=True).strip()

    need(get("/memory@80000000", "reg", "x") == "0 80000000 0 40000000", "DT memory range")
    mmc = get("/aliases", "mmc0")
    need(mmc.endswith("/mmc@fa10000") and get(mmc, "status") == "okay" and
         get(mmc, "bus-width", "u") == "8" and get(mmc, "non-removable", "x") == "",
         "eMMC controller")


def check(out):
    linux, uboot, boot, tee = (out / name for name in ("linux", "uboot", "boot", "optee"))
    check_tee(tee / "core/tee.elf")
    source = Path(__file__).resolve().parents[1] / "board-support/trusted-firmware-a-2.15+git" / DDR
    data = (source / (NAME + ".h")).read_bytes() + (source / (NAME + ".dtsi")).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    need((boot / ".ddr-config").read_text().split() == [NAME + ".h", "0x40000000ULL", digest],
         "TF-A DDR configuration")
    tfa = out / "tfa" / ("0x40000000ULL-" + digest) / "k3low/am62lx/release"
    deps = (tfa / "bl1/am62lx_ddr_config.d").read_text().split()
    need(str(DDR / (NAME + ".dtsi")) in deps, "BL1 DDR include missing")
    for file, part, source in [("tiboot3.bin", "bl1.bin", tfa / "bl1.bin"),
                               ("tispl.bin", "bl31.bin", tfa / "bl31.bin"),
                               ("tispl.bin", "bl32.bin", tee / "core/tee-pager_v2.bin")]:
        data = source.read_bytes()
        need(data and (boot / part).read_bytes() == data and (boot / file).read_bytes().count(data) == 1,
             "boot payload mismatch " + part)
    dtb = linux / "arch/arm64/boot/dts/ti/k3-am62l3-evm.dtb"
    for tree in (dtb, uboot / "dts/dt.dtb", uboot / "spl/dts/dt-spl.dtb"):
        check_dt(tree)
    cfg = dict(line.split("=", 1) for line in (uboot / ".config").read_text().splitlines()
               if line.startswith("CONFIG_"))
    need(cfg["CONFIG_OF_SYSTEM_SETUP"] == "y", "TI system FDT fixups")
    def value(key):
        return int(cfg["CONFIG_K3_" + key], 0)
    start, end = value("ATF_LOAD_ADDR"), value("OPTEE_LOAD_ADDR")
    limit = end + value("OPTEE_RESERVED_SIZE")
    need(start == BASE and start + value("ATF_RESERVED_SIZE") == end == 0x80200000
         and 0x80a00000 <= limit <= BASE + SIZE, "TF-A and OP-TEE carveouts")
    conf = (tee / "conf.mk").read_text().replace(" ", "").splitlines()
    need({"CFG_TZDRAM_START=0x80200000", "CFG_TZDRAM_SIZE=0x00400000",
          "CFG_SHMEM_START=(0x80200000+0x00400000)", "CFG_SHMEM_SIZE=0x00400000"} <= set(conf),
         "OP-TEE secure and shared ranges")
    env = (uboot / "include/generated/environment.h").read_text()
    def address(key):
        return int(re.search(r"\\0" + key + r"=(0x[a-fA-F0-9]+)\\0", env)[1], 16)
    image = linux / "arch/arm64/boot/Image"
    with image.open("rb") as f:
        offset, size, flags = struct.unpack_from("<QQQ", f.read(64), 8)
    load, tree = address("loadaddr"), address("fdtaddr")
    need(flags & 8 and (load - offset) % (2 << 20) == 0 and size > 0 and
         limit <= load and load + max(size, image.stat().st_size) <= tree and
         tree + dtb.stat().st_size + (1 << 20) <= BASE + SIZE, "Linux Image or FDT placement")
    print("PASS 1 GiB BL1 DDR, OP-TEE, SPL, U-Boot, Linux and 8-bit eMMC controller")
    print("Static layout only. No boot or storage capacity test.")


if __name__ == "__main__":
    try:
        check(Path(sys.argv[1]))
    except (OSError, ValueError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        sys.exit("FAIL: " + str(exc))
