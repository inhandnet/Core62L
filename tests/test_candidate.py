# SPDX-License-Identifier: Apache-2.0
"""Candidate identities and the separation from development images."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_candidate as candidate
import check_image as image
import sbom


class Candidate(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.tmp = Path(d.name)
        self.commit = "a" * 40

    def test_development_identity(self):
        self.assertEqual(image.identity(), b"SOM_PRODUCT=Core62L\nSOM_STATUS=DEVELOPMENT_UNTESTED\n")

    def test_candidate_identity(self):
        self.assertEqual(image.identity(("V1.0.0", self.commit)),
                         b"SOM_PRODUCT=Core62L\nSOM_VERSION=V1.0.0\nSOM_SOURCE_COMMIT=" + b"a"*40 + b"\n")
        self.assertNotEqual(image.identity(("V1.0.0", self.commit)), image.identity())

    def test_invalid_versions(self):
        for version in ["V1.0.0-rc1", "v1.0.0", "V1.00.0", "V1.0", "../bad", "V1.0.0\n"]:
            with self.subTest(version=version), self.assertRaises(ValueError):
                image.identity((version, self.commit))

    def test_invalid_source(self):
        for commit in ["HEAD", self.commit[:12], "z"*40, self.commit + "\n"]:
            with self.subTest(commit=commit), self.assertRaises(ValueError):
                image.identity(("V1.0.0", commit))

    def test_separate_output(self):
        root = self.tmp / "repo"
        root.mkdir()
        for bad in [root, root / "out", self.tmp]:
            with self.assertRaises(ValueError):
                candidate.destination(root, bad)
        self.assertEqual(candidate.destination(root, self.tmp / "fresh"), self.tmp / "fresh")

    def test_git_checkout(self):
        def git(*args):
            return subprocess.check_output(["git", "-c", "user.name=Test", "-c",
                                            "user.email=test@example.invalid", "-c", "commit.gpgSign=false",
                                            *args], cwd=self.tmp)

        git("init", "-q", "-b", "main")
        ignore = self.tmp / ".gitignore"
        ignore.write_text("leftover\n")
        git("add", ".gitignore")
        git("commit", "-qm", "test: start")
        self.assertEqual(candidate.source(self.tmp), git("rev-parse", "HEAD").decode().strip())
        (self.tmp / "leftover").touch()
        with self.assertRaises(ValueError):
            candidate.source(self.tmp)
        (self.tmp / "leftover").unlink()
        ignore.write_text("changed\n")
        with self.assertRaises(ValueError):
            candidate.source(self.tmp)

    def test_no_development_relabel(self):
        (self.tmp / "verified.json").write_text("{}")
        with self.assertRaisesRegex(ValueError, "inventory version"):
            sbom.generate(self.tmp, "V1.0.0")

    def test_no_candidate_relabel(self):
        (self.tmp / "verified.json").write_text(json.dumps({
            "candidate": "V1.0.0", "sourceCommit": self.commit}))
        for wrong in ["V1.0.1", "development"]:
            with self.assertRaisesRegex(ValueError, "inventory version"):
                sbom.generate(self.tmp, wrong)
