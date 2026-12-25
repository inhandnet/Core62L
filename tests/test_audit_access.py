# SPDX-License-Identifier: Apache-2.0
"""The access audit starts again whatever the file with its read position holds."""
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
from pathlib import Path
from unittest import mock
import os
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "filesystem/overlay/usr/lib/som-ota/audit-access"
# Three entries of one boot. Like the real program, it refuses a position that it does not know.
JOURNALCTL = r"""#!/usr/bin/python3
import json, sys
entries = [("sudo", "debian : TTY=ttyS0 ; PWD=/ ; USER=root ; COMMAND=/bin/true"), ("sshd", "Accepted password for debian from 192.0.2.7 port 40000 ssh2"),
           ("login", "pam_unix(login:session): session opened for user debian(uid=1000) by (uid=0)")]
after = [a.split("=", 1)[1] for a in sys.argv if a.startswith("--after-cursor=")]
first = 0
if after:
    if after[0] not in ("p0", "p1", "p2"):
        sys.exit("Failed to seek to cursor: Invalid argument")
    first = int(after[0][1]) + 1
elif "--boot" not in sys.argv:
    first = 3
if "--lines=0" not in sys.argv:
    for i, (name, text) in list(enumerate(entries))[first:]:
        print(json.dumps({"SYSLOG_IDENTIFIER": name, "MESSAGE": text, "__CURSOR": f"p{i}"}), flush=True)
"""


class AuditAccess(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        for name, text in (("journalctl", JOURNALCTL), ("audit-log", f'#!/bin/sh\necho "$1" >> {self.dir}/audit.log\n')):
            (self.dir / name).write_text(text)
            (self.dir / name).chmod(0o755)
        loader = SourceFileLoader("audit_access", str(SCRIPT))
        self.service = module_from_spec(spec_from_loader("audit_access", loader))
        with mock.patch("sys.dont_write_bytecode", True):
            loader.exec_module(self.service)
        self.position, self.old = self.dir / "run/audit-access.position", self.dir / "audit/.access-cursor"
        self.old.parent.mkdir()
        self.service.AUDIT_LOG = str(self.dir / "audit-log")
        self.service.POSITION, self.service.OLD_POSITION = str(self.position), str(self.old)
        self.service.CONF = str(self.dir / "audit.conf")

    def start(self):
        """What one start of the service records. It ends when the journal ends."""
        log = self.dir / "audit.log"
        log.unlink(missing_ok=True)
        with mock.patch.dict(os.environ, {"PATH": f"{self.dir}:{os.environ['PATH']}"}):
            self.service.main()
        return log.read_text().split() if log.exists() else []

    def test_a_boot_is_read_from_its_first_entry(self):
        self.assertEqual(self.start(), ["sudo", "login", "login"])
        self.assertEqual(self.position.read_text(), "p2")

    def test_a_restart_repeats_nothing(self):
        self.position.parent.mkdir()
        self.position.write_text("p0")
        self.assertEqual(self.start(), ["login", "login"])
        self.assertEqual(self.start(), [])

    def test_an_unusable_position_does_not_stop_the_audit(self):
        self.position.parent.mkdir()
        for content in (b"", b"\n", b"damaged", b"\0" * 122, b"\xff\xfe"):
            self.position.write_bytes(content)
            self.assertEqual(self.start(), ["sudo", "login", "login"], content)

    def test_the_file_of_earlier_versions_is_removed_and_never_read(self):
        for content in (b"", b"p2"):
            self.old.write_bytes(content)
            self.position.unlink(missing_ok=True)
            self.assertEqual(self.start(), ["sudo", "login", "login"], content)
            self.assertFalse(self.old.exists())

    def test_switched_off(self):
        (self.dir / "audit.conf").write_text('AUDIT_ACCESS="no"\n')
        self.assertEqual(self.start(), [])


if __name__ == "__main__":
    unittest.main()
