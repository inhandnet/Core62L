#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Offline development build only. Never use these fixtures for production trust.
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
out=$(realpath -m "${OUT:-$PWD/out}")
u="$PWD/board-support/ti-u-boot-2026.01+git"
obj="$out/uboot"
boot="$out/boot"
fw="$PWD/board-support/prebuilt-images/am62lxx-evm"
keys="$out/fixtures"
[[ "$out/" != "$PWD/board-support/"* && ! -L $boot && ! -L $obj ]]
for file in tiboot3.bin tispl.bin u-boot.img; do
    [[ ! -e $boot/$file && ! -L $boot/$file ]] || { echo "Use fresh build outputs." >&2; exit 2; }
done
for file in "$boot"/{bl1,bl31,bl32}.bin "$obj"/{dts/dt.dtb,u-boot-nodtb.bin,spl/u-boot-spl.bin} \
            "$fw"/ti-sysfw/ti-fs-firmware-am62lx-hs-{enc,cert}.bin "$keys"/custMpk.{key,crt}; do
    [[ -f $file && -s $file && ! -L $file ]] || { echo "Missing or invalid input: $file" >&2; exit 2; }
done
# TI and upstream U-Boot publish the .key and .pem names as the same blob.
[[ $(git hash-object --no-filters "$keys/custMpk.key") == adba378c80085350d4f79523eae11b6139111f32 &&
   $(git hash-object --no-filters "$keys/custMpk.crt") == 01bd64aae577f87d2d0d1e4f737cd6715a8d59e1 ]] ||
    { echo "Unexpected development fixture." >&2; exit 2; }
(
    cd "$fw/ti-sysfw"
    sha256sum -c - <<'SUM'
1a420bd60eb158f4e6d8f345bde5131811ca6f88d6476afbce90929e032109ff  ti-fs-firmware-am62lx-hs-enc.bin
d0931a3e7295f91195c0a947185811817929a4549ff69a112b7e32c5271dc7dd  ti-fs-firmware-am62lx-hs-cert.bin
SUM
)
hdr=core62l_ddr4_1gb_800.h
path="$PWD/board-support/trusted-firmware-a-2.15+git/plat/ti/k3low/common/drivers/k3-ddrss/$hdr"
dtsi="${path%.h}.dtsi"
[[ $(sha256sum < "$dtsi" | cut -d' ' -f1) == 4ce3c66783955410990d6d99ef1f3d7cc8787490e68a0bed1ad4f515a3ce0e03 ]] ||
    { echo 'Unexpected 1 GiB DDR4 configuration.' >&2; exit 1; }
digest=$(cat "$path" "$dtsi" | sha256sum | cut -d' ' -f1)
grep -Fxq "$hdr 0x40000000ULL $digest" "$boot/.ddr-config"
for stage in bl1 bl31; do
    cmp "$boot/$stage.bin" "$out/tfa/0x40000000ULL-$digest/k3low/am62lx/release/$stage.bin"
done
cmp "$boot/bl32.bin" "$out/optee/core/tee-pager_v2.bin"
grep -Fxq CFG_TEE_CORE_LOG_LEVEL=1 "$out/optee/conf.mk"
grep -Fxq CONFIG_K3_OPTEE_LOAD_ADDR=0x80200000 "$obj/.config"
python3 -I scripts/check-uboot.py "$obj" AM62L31

# Keep all intermediate files, including Binman's development fixtures, in
# a temporary directory. Do not use Make's permissive missing-blob options.
python3 -I - "$out" "$u" "$fw" <<'PY'
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

out, src, fw = map(Path, sys.argv[1:])
obj, boot = out / "uboot", out / "boot"
keydir = Path("arch/arm/mach-k3/keys")
tifs = fw / "ti-sysfw/ti-fs-firmware-am62lx-hs-enc.bin"
cert = fw / "ti-sysfw/ti-fs-firmware-am62lx-hs-cert.bin"


def part(data, table, name):
    entries = [(pos, size) for pos, size, key in table if key == name]
    if len(entries) != 1:
        sys.exit("Invalid map entry: " + name)
    start, length = entries[0]
    if length <= 0 or start + length > len(data):
        sys.exit("Invalid map range: " + name)
    return data[start:start + length]


def verify(image, sources):
    data = Path(image).read_bytes()
    table = []
    for line in Path(image + ".map").read_text().splitlines()[1:]:
        position, _, size, name = line.split()
        table.append((int(position, 16), int(size, 16), name))
    if part(data, table, image) != data:
        sys.exit("Incorrect image size: " + image)
    for name, source in sources.items():
        if part(data, table, name) != source.read_bytes():
            sys.exit("Embedded component differs: " + name)
    if image == "u-boot.img":
        for node in ("uboot", "fdt-0"):
            value = subprocess.check_output(
                ["fdtget", "-t", "bx", image, "/images/" + node + "/hash", "value"], text=True)
            expected = bytes(int(b, 16) for b in value.split())
            if hashlib.sha512(part(data, table, node)).digest() != expected:
                sys.exit("FIT digest mismatch: " + node)
    else:
        part(data, table, "ti-secure-rom")
    print(image, len(data), hashlib.sha256(data).hexdigest(), "checked", *sources)


with tempfile.TemporaryDirectory(prefix="binman-", dir=out) as tmp:
    os.chdir(tmp)
    keydir.mkdir(parents=True)
    for ext in ("key", "crt", "pem"):
        target = "key" if ext == "pem" else ext
        (keydir / ("custMpk." + ext)).symlink_to(out / "fixtures" / ("custMpk." + target))
    (Path("u-boot.dtb")).write_bytes((obj / "dts/dt.dtb").read_bytes())
    env = dict(PATH=os.environ["PATH"], HOME=tmp, TMPDIR=tmp, LANG="C", TZ="UTC",
               SOURCE_DATE_EPOCH="1767225600", PYTHONDONTWRITEBYTECODE="1",
               PYTHONPATH=str(obj / "scripts/dtc/pylibfdt"))
    command = [
        src / "tools/binman/binman", "--toolpath", obj / "tools", "build", "-u",
        "-d", "u-boot.dtb", "-O", ".", "-m", "-I", ".", "-I", obj, "-I", src,
        "-I", src / "board/ti/am62lx", "-I", fw,
        "-a", "of-list=ti/k3-am62l3-evm", "-a", "default-dt=ti/k3-am62l3-evm",
        "-a", "spl-dtb=y", "-a", f"atf-bl1-path={boot}/bl1.bin",
        "-a", f"atf-bl31-path={boot}/bl31.bin", "-a", f"tee-os-path={boot}/bl32.bin",
    ]
    result = subprocess.run(command, env=env, stderr=subprocess.STDOUT, stdout=subprocess.PIPE)
    sys.stdout.buffer.write(result.stdout)
    if result.returncode or any(word in result.stdout.lower() for word in (b"missing", b"fake blob")):
        sys.exit("Binman did not produce a complete result")
    board = Path("combined-tifs-cfg.bin")
    verify("tiboot3.bin", {"atf-bl1": boot / "bl1.bin", "tifs-enc.bin": tifs,
                           "sysfw-data.bin": board, "tifs-cert.bin": cert})
    verify("tispl.bin", {"atf-bl31": boot / "bl31.bin", "tifs-enc2.bin": tifs,
                         "sysfw-data2.bin": board, "tifs-cert2.bin": cert,
                         "tee-os": boot / "bl32.bin", "u-boot-spl": obj / "spl/u-boot-spl.bin"})
    verify("u-boot.img", {"blob": obj / "u-boot-nodtb.bin", "blob-ext": obj / "dts/dt.dtb"})
    for image in ("tiboot3.bin", "tispl.bin", "u-boot.img"):
        with (boot / image).open("xb") as output:
            output.write(Path(image).read_bytes())
    os.chdir(out)
PY
