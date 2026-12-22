# SPDX-License-Identifier: GPL-2.0+
"""Build the actual board source with a fake MMC and real libfdt."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "board-support/ti-u-boot-2026.01+git/board/ti/am62lx"
DT = b"""/dts-v1/;
/ {
    aliases { ethernet0 = &first; ethernet1 = &second; };
    first: port-a { mac-address = [02 00 00 00 00 11]; };
    second: port-b { mac-address = [02 00 00 00 00 22]; };
};
"""


def exercise(directory, tree=None, sanitize=False):
    # Header shims provide only the narrow U-Boot interfaces in identity_host.c.
    for name in ("asm/unaligned.h", "linux/errno.h", "linux/libfdt.h", "memalign.h",
                 "mmc.h", "net-common.h", "u-boot/crc.h"):
        path = directory / name
        path.parent.mkdir(exist_ok=True)
        path.write_text("#include_next <linux/errno.h>\n" if name == "linux/errno.h" else "")
    exe = directory / "identity"
    flags = ["-fsanitize=address,undefined", "-fno-sanitize-recover=all", "-no-pie"] if sanitize else []
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", *flags,
                    "-I", directory, "-I", BOARD, ROOT / "tests/identity_host.c",
                    "-o", exe, "-lfdt", "-lz"], check=True)
    if tree is None:
        tree = directory / "fixture.dtb"
        subprocess.run(["dtc", "-I", "dts", "-O", "dtb", "-o", tree, "-"], input=DT, check=True)
    if not tree.is_file() or tree.is_symlink():
        raise ValueError("Expected a regular DTB")
    result = subprocess.run([exe, tree], capture_output=True, text=True)
    if result.returncode or result.stderr:
        raise RuntimeError((result.returncode, result.stderr))
    return result.stdout


class Identity(unittest.TestCase):
    def test_record_and_fdt(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(exercise(Path(d)), "PASS 48 identity cases\n")
