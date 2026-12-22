# SPDX-License-Identifier: Apache-2.0
"""Release metadata, draft comparison and board test recording."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import release

V = "V1.0.0"
HEAD = "a" * 40


class Release(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.d = Path(temp.name)
        for name in (f"Core62L-SDFLASH-{V}-20261222.img.xz", f"Core62L-BURN-{V}-20261222.img.xz",
                     f"Core62L-{V}.raucb", f"Core62L-{V}-packages.tsv", "CHANGELOG.en.md", "CHANGELOG.zh.md",
                     "release-body.md"):
            (self.d / name).write_text(name)
        with patch.object(release.changelog, "git", return_value=HEAD + "\n"), \
                patch.object(release.changelog, "history", return_value=[{"version": V, "notes": {"en": "x"}}]):
            release.assets(V, self.d, 1000)
        self.data = json.loads((self.d / "release.json").read_text())
        self.image = self.data["image"]["sha256"]

    def test_metadata(self):
        self.assertEqual((self.data["board"], self.data["version"]), ("core62l", V))
        self.assertEqual(self.data["source"], {"repository": "inhandnet/Core62L", "commit": HEAD, "tag": V})
        self.assertRegex(self.data["os"]["kernel"], r"^6\.18\.\d+$")
        self.assertIs(self.data["validation"]["hardwareBootTest"], False)
        sums = (self.d / "SHA256SUMS").read_text()
        self.assertIn(f"{self.image}  {self.data['image']['name']}\n", sums)
        self.assertNotIn("release-body.md", sums)
        body = (self.d / "release-body.md").read_text()
        self.assertIn("erases the eMMC", body)
        self.assertNotIn("@VERSION@", body)

    def test_missing_image(self):
        (self.d / f"Core62L-{V}.raucb").unlink()
        with self.assertRaisesRegex(ValueError, "expected one"), \
                patch.object(release.changelog, "git", return_value=HEAD), \
                patch.object(release.changelog, "history", return_value=[]):
            release.assets(V, self.d, 1000)

    def test_finalize(self):
        release.finalize(V, self.d, self.image, "SD installation, login", "CAN")
        data = json.loads((self.d / "release.json").read_text())
        self.assertIs(data["validation"]["hardwareBootTest"], True)
        self.assertEqual(json.loads((self.d / "validation.json").read_text())["notTested"], ["CAN"])
        self.assertIn("Not tested: CAN.", (self.d / "validation.md").read_text())
        for line in (self.d / "SHA256SUMS").read_text().splitlines():
            value, name = line.split("  ")
            self.assertEqual(hashlib.sha256((self.d / name).read_bytes()).hexdigest(), value)

    def test_finalize_rejects(self):
        for image, tested in (("b" * 64, "login"), (self.image, " , "), (self.image, "serial number: 12345")):
            with self.subTest(tested=tested), self.assertRaises(ValueError):
                release.finalize(V, self.d, image, tested, "")
        (self.d / "release.json").write_text("{}")
        with self.assertRaises(ValueError):
            release.finalize(V, self.d, self.image, "login", "")

    def test_remote(self):
        def draft(**change):
            names = [line.split("  ")[1] for line in (self.d / "SHA256SUMS").read_text().splitlines()] + ["SHA256SUMS"]
            rows = [{"name": n, "state": "uploaded",
                     "digest": "sha256:" + hashlib.sha256((self.d / n).read_bytes()).hexdigest()} for n in names]
            data = {"draft": True, "assets": rows, **change}
            path = self.d.parent / (self.d.name + ".json")
            self.addCleanup(path.unlink, True)
            path.write_text(json.dumps(data))
            return path, rows
        release.remote(self.d, draft()[0])
        rows = draft()[1]
        for bad in ({"draft": False}, {"assets": rows[1:]}, {"assets": rows + [{"name": "extra"}]},
                    {"assets": [{**rows[0], "digest": "sha256:0"}] + rows[1:]}):
            with self.assertRaises(ValueError):
                release.remote(self.d, draft(**bad)[0])

    def test_event(self):
        env = {"VERSION": V, "GITHUB_REPOSITORY": "inhandnet/Core62L", "GITHUB_ACTOR_ID": "49704703",
               "GITHUB_ACTOR": "owner", "GITHUB_TRIGGERING_ACTOR": "owner", "GITHUB_SHA": HEAD,
               "GITHUB_EVENT_NAME": "push", "GITHUB_REF": "refs/tags/" + V}
        kind = "tag"

        def git(*args):
            if args[0] == "merge-base" and ancestor is False:
                raise subprocess.CalledProcessError(1, "git")
            return kind if args[0] == "cat-file" else HEAD
        ancestor = True
        with patch.object(release.changelog, "git", git), patch.object(release.changelog, "history"):
            self.assertEqual(release.event(env), HEAD)
            self.assertEqual(release.event({**env, "GITHUB_EVENT_NAME": "workflow_dispatch"}), HEAD)
            for key, value in (("GITHUB_ACTOR_ID", "1"), ("GITHUB_TRIGGERING_ACTOR", "other"), ("GITHUB_SHA", "b" * 40),
                               ("GITHUB_REF", "refs/heads/master"), ("GITHUB_EVENT_NAME", "pull_request"),
                               ("GITHUB_REPOSITORY", "fork/Core62L"), ("VERSION", "V1.0")):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    release.event({**env, key: value})
            kind = "commit"
            with self.assertRaises(ValueError):
                release.event(env)
            kind, ancestor = "tag", False
            with self.assertRaises(subprocess.CalledProcessError):
                release.event(env)


if __name__ == "__main__":
    unittest.main()
