# SPDX-License-Identifier: Apache-2.0
"""Use only isolated temporary repositories, synthetic XZ data and test receipts."""
import hashlib
import json
import lzma
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import sbom

INVENTORY = b"package\tversion\tarchitecture\tsource\tsource_version\ndemo\t1.0\tarm64\tdemo\t1.0\n"
TAG = "V1.0.0"
IMG = f"core62l-{TAG}.img.xz"
SBOM = f"core62l-{TAG}.spdx.json"
REPORT, LIST, OFFER = "validation.json", "packages.tsv", "SOURCE-OFFER.md"
DATA = b"synthetic data only\n" * 6000
XZ = lzma.compress(DATA)


def encode(obj):
    return (json.dumps(obj) + "\n").encode()


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Package(unittest.TestCase):
    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.root, env=self.env,
                                       encoding="utf-8", stderr=subprocess.PIPE).strip()

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0")
        self.git("init", "--quiet", "--initial-branch=main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.git("commit", "--allow-empty", "-m",
                 "feat: add example\n\nMessage:\n  en: Add a sample\n  zh: \u6dfb\u52a0\u793a\u4f8b")
        self.commit = self.git("rev-parse", "HEAD")
        self.inputs = self.root / "inputs"
        self.payload = self.root / "payload"
        self.output = self.root / "out"
        self.inputs.mkdir()
        self.payload.mkdir()
        for name in ("base.tar", "compiler.tar"):
            (self.inputs / name).write_bytes(name.encode())
        self.tests = {"tests": [{"id": "example", "item": "Synthetic only", "result": "passed"}],
                      "counts": {"passed": 1, "failed": 0, "skipped": 0}}
        self.sbom = sbom.document(TAG, "6.12-test", digest(XZ), INVENTORY.decode(), "2026-01-01T00:00:00Z")
        self.files = {IMG: XZ, SBOM: encode(self.sbom), REPORT: encode(self.tests),
                      OFFER: b"Synthetic example only.\n", LIST: INVENTORY}
        self.lock = {
            "tag": TAG, "commit": self.commit, "board": "core62l", "kernel": "6.12-test",
            "build": True, "imageStructure": True, "hardwareBootTest": True,
            "packagesSha256": digest(self.files[LIST]), "sourceOfferSha256": digest(self.files[OFFER]),
            "requiredTests": ["example"], "uncompressedBytes": len(DATA),
            "testedImageSha256": digest(XZ), "reportSha256": digest(self.files[REPORT]),
            "rootfs": {"file": "base.tar", "tag": "base-1", "sha256": digest(b"base.tar")},
            "toolchain": {"file": "compiler.tar", "sha256": digest(b"compiler.tar"),
                          "source": "https://example.invalid/compiler.tar"},
        }

    def stage(self, tag="annotated"):
        if tag == "annotated":
            self.git("tag", "-a", TAG, "-m", TAG)
        elif tag == "lightweight":
            self.git("tag", TAG)
        for name, data in self.files.items():
            (self.payload / name).write_bytes(data)
        (self.inputs / "expected.json").write_bytes(encode(self.lock))

    def cli(self, code=0, reason="", output=None, existing=False):
        output = output or self.output
        args = [sys.executable, "-B", str(SCRIPTS / "package_release.py"), "--inputs", str(self.inputs),
                "--payload", str(self.payload), "--output", str(output)]
        p = subprocess.run(args, cwd=self.root, env=self.env, capture_output=True,
                           encoding="utf-8", timeout=20)
        self.assertEqual(p.returncode, code, (p.stderr, p.stdout))
        self.assertEqual(p.stderr, "")
        report = json.loads(p.stdout)
        self.assertEqual(report["local"], ("PASS", "FAIL", "BLOCKED")[code])
        self.assertFalse(report["publication_authorized"])
        self.assertEqual(report["board_execution"], "INCONCLUSIVE")
        if code:
            self.assertIn(reason, report["reason"])
            if not existing:
                self.assertFalse(output.exists())
        else:
            self.assertEqual(report["commit"], self.commit)
            self.assertEqual(report["files_verified"], 8)
        return report

    def test_package(self):
        self.stage()
        self.cli()
        self.assertEqual({p.name for p in self.output.iterdir()}, {"assets", "release-body.md"})
        assets = self.output / "assets"
        expected = set(self.files) | {"CHANGELOG.en.md", "CHANGELOG.zh.md", "release.json"}
        self.assertEqual({p.name for p in assets.iterdir()}, expected | {"SHA256SUMS"})
        sums = "".join(f"{digest((assets / n).read_bytes())}  {n}\n" for n in sorted(expected))
        self.assertEqual((assets / "SHA256SUMS").read_text(), sums)
        for name, data in self.files.items():
            self.assertEqual((assets / name).read_bytes(), data)
        doc = json.loads((assets / "release.json").read_bytes())
        self.assertEqual(doc["source"], dict(repository="inhandnet/Core62L", tag=TAG, commit=self.commit))
        self.assertEqual(doc["os"]["desktop"], "console")
        self.assertEqual(doc["image"]["minimumCardBytes"], len(DATA))
        self.assertEqual(doc["history"][0]["commit"], self.commit)
        self.assertNotIn("example.invalid", json.dumps(doc))
        for lang in ("en", "zh"):
            notes = doc["history"][0]["notes"][lang]
            self.assertIn(self.commit, notes)
            self.assertIn(notes, (assets / f"CHANGELOG.{lang}.md").read_text())
            self.assertIn(notes, (self.output / "release-body.md").read_text())
        second = self.root / "other"
        self.cli(output=second)
        for file in self.output.rglob("*"):
            if file.is_file():
                self.assertEqual(file.read_bytes(), (second / file.relative_to(self.output)).read_bytes())

    def test_tag_not_head(self):
        self.lock["minimumCardBytes"] = 2 * len(DATA)
        self.stage()
        self.git("commit", "--allow-empty", "-m", "unreleased")
        self.cli()
        doc = json.loads((self.output / "assets/release.json").read_bytes())
        self.assertEqual(doc["image"]["minimumCardBytes"], 2 * len(DATA))
        self.assertNotIn("unreleased", json.dumps(doc))

    def test_missing_tag(self):
        self.stage(None)
        self.cli(2, "missing local version tag")

    def test_lightweight_tag(self):
        self.stage("lightweight")
        self.cli(1, "annotated")

    def test_bad_message(self):
        self.git("commit", "--allow-empty", "-m", "invalid")
        self.lock["commit"] = self.git("rev-parse", "HEAD")
        self.stage()
        self.cli(1, "lowercase English subject")

    def test_existing_directory(self):
        self.stage()
        self.output.mkdir()
        (self.output / "saved").write_text("keep")
        self.cli(1, "new directory", existing=True)
        self.assertEqual((self.output / "saved").read_text(), "keep")

    def test_nested_output(self):
        self.stage()
        self.cli(1, "nested", self.payload / "out")

    def test_symbolic_payload(self):
        del self.files[OFFER]
        self.stage()
        (self.payload / OFFER).symlink_to(self.inputs / "base.tar")
        self.cli(1, "standalone")

    def test_hardlinked_payload(self):
        del self.files[OFFER]
        self.stage()
        (self.payload / OFFER).hardlink_to(self.inputs / "base.tar")
        self.cli(1, "standalone")

    def test_failed_report(self):
        self.tests["tests"][0]["result"] = "failed"
        self.files[REPORT] = encode(self.tests)
        self.lock["reportSha256"] = digest(self.files[REPORT])
        self.stage()
        self.cli(1, "unsuccessful")

    def test_truncated_header(self):
        self.files[IMG] = b"synthetic"
        self.lock["testedImageSha256"] = digest(self.files[IMG])
        self.stage()
        self.cli(1, "XZ truncated")

    def test_corrupt_image(self):
        self.files[IMG] = b"synthetic" * 4
        self.lock["testedImageSha256"] = digest(self.files[IMG])
        self.stage()
        self.cli(1, "LZMAError")

    def test_spdx_binding(self):
        for kind in ("two-items", "wrong-image", "bad-component", "dangling-link", "wrong-debian"):
            with self.subTest(kind=kind):
                doc = json.loads(encode(self.sbom))
                if kind == "two-items":
                    doc["packages"] = doc["packages"][:2]
                elif kind == "wrong-image":
                    doc["packages"][0]["checksums"][0]["checksumValue"] = "f"*64
                elif kind == "bad-component":
                    doc["packages"][3]["versionInfo"] = "other"
                elif kind == "wrong-debian":
                    doc["packages"][-1]["versionInfo"] = "9.0"
                else:
                    doc["relationships"][1]["relatedSpdxElement"] = "SPDXRef-Unknown"
                self.files[SBOM] = encode(doc)
                self.stage(None if (self.payload / LIST).exists() else "annotated")
                self.cli(1, "SPDX inventory")

    def test_missing_inputs(self):
        self.stage()
        for name in ("compiler.tar", "base.tar", "expected.json"):
            with self.subTest(name=name):
                path = self.inputs / name
                data = path.read_bytes()
                path.unlink()
                self.cli(2, "missing file")
                path.write_bytes(data)


def reject(name, change, code, reason):
    def invalid(self):
        change(self)
        self.stage()
        self.cli(code, reason)
    setattr(Package, "test_" + name, invalid)


for name in (IMG, SBOM, LIST, OFFER, REPORT):
    reject("missing_" + name.replace(".", "_"), lambda s, n=name: s.files.pop(n), 2, "missing payload")
for flag in ("hardwareBootTest", "imageStructure", "build"):
    reject("missing_" + flag, lambda s, k=flag: s.lock.pop(k), 2, "missing field")
    reject("false_" + flag, lambda s, k=flag: s.lock.update({k: False}), 1, "unconfirmed")

for name, change, reason in [
    ("substitute_offer", lambda s: s.files.update({OFFER: b"Another text"}), "independent digest"),
    ("substitute_list", lambda s: s.files.update({LIST: INVENTORY.replace(b"1.0", b"2.0")}), "independent digest"),
    ("extra", lambda s: s.files.update({"extra": b"unexpected"}), "unexpected"),
    ("inventory", lambda s: s.files.update({LIST: b"one column"}), "packages.tsv"),
    ("offer", lambda s: s.files.update({OFFER: b" "}), "source offer"),
    ("tag", lambda s: s.lock.update(tag="V01.0.0"), "stable version"),
    ("commit", lambda s: s.lock.update(commit="0" * 40), "tag and receipt"),
    ("board", lambda s: s.lock.update(board="different"), "wrong board"),
    ("kernel", lambda s: s.lock.update(kernel="6.9-other"), "SBOM kernel"),
    ("boolean", lambda s: s.lock.update(build=1), "unconfirmed"),
    ("capacity", lambda s: s.lock.update(minimumCardBytes=1), "card capacity"),
    ("toolchain", lambda s: s.lock["toolchain"].update(sha256="0" * 64), "input digest"),
    ("rootfs", lambda s: s.lock["rootfs"].update(sha256="0" * 64), "input digest"),
    ("report", lambda s: s.lock.update(reportSha256="0" * 64), "report digest"),
    ("image", lambda s: s.lock.update(testedImageSha256="0" * 64), "tested image"),
]:
    reject(name, change, 1, reason)
