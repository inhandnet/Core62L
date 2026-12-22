# SPDX-License-Identifier: Apache-2.0
"""Modules of one family share commands, paths, services and build variables.

Only values may name the product: model, host name, artifact and board file names.
"""
from pathlib import Path
import re
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[1]
LAYERS = ("filesystem", "rootfs")
# The product compatible string is a value read from the device tree.
VALUE = re.compile(r"inhand,core62l(?:-evm)?")


class FamilyInterface(unittest.TestCase):
    def files(self, *paths):
        names = subprocess.check_output(["git", "ls-files", "-co", "--exclude-standard", "-z", *paths],
                                        cwd=ROOT, text=True).split("\0")
        return [name for name in names if name and (ROOT / name).is_symlink() or (ROOT / name).is_file()]

    def test_names(self):
        found = [name for name in self.files(*LAYERS, "scripts", "configs", "layout")
                 if re.search("core62l", name, re.I)]
        self.assertEqual(found, [], "Name commands, units and scripts for the family (som)")

    def test_system_content(self):
        for name in self.files(*LAYERS):
            path = ROOT / name
            text = str(path.readlink()) if path.is_symlink() else path.read_text(errors="ignore")
            for number, line in enumerate(text.splitlines(), 1):
                self.assertNotRegex(VALUE.sub("", line), "core62l", f"{name}:{number}")

    def test_build_variables(self):
        # Silicon settings may keep the product name. User settings may not.
        for name in self.files("scripts"):
            for word in re.findall(r"\bCORE62L_[A-Z0-9_]+", (ROOT / name).read_text(errors="ignore")):
                self.assertIn(word, {"CORE62L_AM62L32"}, name)


if __name__ == "__main__":
    unittest.main()
