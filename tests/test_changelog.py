# SPDX-License-Identifier: Apache-2.0
"""Exercise the release notes CLI in isolated, temporary Git repositories."""
from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "changelog.py"
ZH = "\u6d4b\u8bd5\u53d8\u66f4"
V1 = "V1.0.0"
V2 = "V2.0.0"


class Changelog(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.cwd = Path(directory.name)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        self.env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                        GIT_ALLOW_PROTOCOL="file", GIT_TERMINAL_PROMPT="0")
        self.git("init", "--quiet", "--initial-branch=main")
        self.git("config", "user.name", "Test")
        self.git("config", "user.email", "test@example.invalid")
        self.first = self.commit()

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.cwd, env=self.env,
                                       encoding="utf-8", stderr=subprocess.PIPE).strip()

    def commit(self, kind="feat", text="Initial change", zh=ZH):
        message = f"{kind}: apply change\n\nMessage:\n  en: '{text}'\n  zh: '{zh}'"
        self.git("commit", "--allow-empty", "-m", message)
        return self.git("rev-parse", "HEAD")

    def tag(self, name, ref="HEAD"):
        self.git("tag", "-a", name, "-m", name, ref)

    def cli(self, version=None, ref=None, output="out", reject=None):
        flag = ["--preview"] if version is None else ["--version", version]
        if ref is not None:
            flag.append("--ref=" + ref)
        proc = subprocess.run([sys.executable, "-B", str(SCRIPT), *flag, "--output", output],
                              cwd=self.cwd, env=self.env, capture_output=True, encoding="utf-8",
                              timeout=15)
        folder = self.cwd / output
        if reject:
            self.assertEqual(proc.returncode, 1, proc.stderr)
            self.assertIn(reject, proc.stderr)
            if reject != "new directory":
                self.assertFalse(folder.exists())
            return
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        names = ("CHANGELOG.en.md", "CHANGELOG.zh.md", "release-body.md")
        self.assertEqual(set(names), {p.name for p in folder.iterdir()})
        return tuple((folder / name).read_bytes().decode("utf-8") for name in names)

    def test_first_release(self):
        sha = self.commit("fix(boot)!", "Start the board", "\u542f\u52a8\u677f\u5361")
        en, zh, body = self.cli(V1)
        self.assertIn("### Added\n\n- Initial change", en)
        self.assertIn("### Fixed\n\n- **BREAKING** **boot** Start the board", en)
        self.assertIn("### \u4fee\u590d\n\n- **\u4e0d\u517c\u5bb9\u53d8\u66f4** **boot** \u542f\u52a8\u677f\u5361", zh)
        for doc in en, zh, body:
            self.assertIn("https://github.com/inhandnet/Core62L/commit/" + sha, doc)
        self.assertIn("\u542f\u52a8\u677f\u5361", body)
        self.assertNotIn("\u542f\u52a8\u677f\u5361", en)
        self.assertNotIn("Start the board", zh)
        self.assertIn("/releases/download/V1.0.0/CHANGELOG.zh.md", body)
        self.assertNotIn("/compare/", body)
        self.assertEqual((en, zh, body), self.cli(V1, sha, "other"))

    def test_numeric_version_history(self):
        self.tag("V1.9.0")
        self.commit("docs", "Read the guide")
        self.tag("V1.10.0")
        self.commit("ci", "Validate notes")
        self.tag(V2)
        en, _, body = self.cli(V2, "refs/tags/" + V2)
        self.assertLess(en.index("## V2.0.0"), en.index("## V1.10.0"))
        self.assertLess(en.index("## V1.10.0"), en.index("## V1.9.0"))
        self.assertIn("/compare/V1.10.0...V2.0.0", body)
        self.assertIn("Validate notes", body)
        self.assertNotIn("Read the guide", body)
        self.assertEqual(en.count("Initial change"), 1)

    def test_non_release_tag(self):
        self.git("tag", "base-1")
        self.assertNotIn("base-1", self.cli(V1)[0])

    def test_empty_preview(self):
        self.tag(V1)
        en, zh, body = self.cli()
        self.assertIn("No unreleased changes.", en)
        self.assertIn("\u6682\u65e0\u672a\u53d1\u5e03\u7684\u53d8\u66f4", zh)
        self.assertIn("Initial change", en)
        self.assertNotIn("Initial change", body)

    def test_preview_delta(self):
        self.tag(V1)
        sha = self.commit("sync", "Sync changes")
        en, _, body = self.cli()
        self.assertIn("## Unreleased", en)
        self.assertIn("/compare/V1.0.0..." + sha, body)
        self.assertIn("Sync changes", body)
        self.assertNotIn("Initial change", body)
        self.assertNotIn("/releases/download/", body)

    def test_escape(self):
        self.commit("fix", "[link](file) <details> @sample")
        en, _, _ = self.cli()
        self.assertIn(r"\[link\]\(file\) \<details\> \@sample", en)

    def test_existing_directory(self):
        original = self.cli(V1)
        self.cli(V2, reject="new directory")
        self.assertEqual((self.cwd / "out/CHANGELOG.en.md").read_text(), original[0])

    def test_invalid_version(self):
        for name in ("V1.0", "V01.0.0", "v1.0.0", "V1.0.0-rc1", "1.0.0", "V1.0.0\n"):
            with self.subTest(name=name):
                self.cli(name, reject="stable version")

    def test_invalid_existing_tag(self):
        self.tag("V1.0.0-rc1")
        self.cli(reject="stable version")

    def test_lightweight_tag(self):
        self.git("tag", V1)
        self.cli(V1, reject="annotated")

    def test_misnamed_tag(self):
        self.tag(V1)
        self.git("update-ref", "refs/tags/" + V2, "refs/tags/" + V1)
        self.cli(reject="annotated")

    def test_tag_on_tree(self):
        self.tag(V1, "HEAD^{tree}")
        self.cli(reject="annotated")

    def test_target_mismatch(self):
        self.tag(V1)
        self.commit()
        self.cli(V1, reject="does not match")

    def test_downgrade(self):
        self.tag(V2)
        self.commit()
        self.cli(V1, reject="newer release")

    def test_no_changes(self):
        self.tag(V1)
        self.cli(V2, reject="No changes")

    def test_shared_target(self):
        self.tag(V1)
        self.tag(V2)
        self.cli(reject="No changes")

    def test_reversed_tags(self):
        self.tag(V2)
        self.commit()
        self.tag(V1)
        self.cli(reject="ancestry")

    def test_unrelated_tag(self):
        self.git("checkout", "-qb", "other")
        self.commit("fix", "Side change")
        self.tag(V1)
        self.git("checkout", "-q", "main")
        self.commit("docs")
        self.cli(V2, reject="ancestry")

    def test_merge(self):
        self.git("checkout", "-qb", "other")
        self.commit("fix", "Side change")
        self.git("checkout", "-q", "main")
        self.commit("docs")
        self.git("merge", "--no-ff", "other", "-m", "merge")
        self.cli(reject="linear")

    def test_same_title_other_root_is_included(self):
        self.git("checkout", "--orphan", "second")
        self.git("commit", "--allow-empty", "-m", "chore: add the Apache-2.0 license")
        en, _, _ = self.cli(V1)
        self.assertIn("add the Apache-2", en)

    def test_invalid_before_previous_release(self):
        self.git("commit", "--allow-empty", "-m", "docs: Invalid title")
        self.tag(V1)
        self.commit()
        self.cli(V2, reject="lowercase English subject")

    def test_invalid_after_previous_release(self):
        self.tag(V1)
        self.commit(zh="English")
        self.cli(reject="Chinese")

    def test_shallow(self):
        (self.cwd / ".git/shallow").write_text(self.first + "\n")
        self.cli(V1, reject="full history")

    def test_bad_ref(self):
        self.cli(V1, "--help", reject="Invalid source")
        self.cli(V1, "missing", reject="cannot read")

    def test_numeric_tag_without_prefix(self):
        self.tag("1.0.1")
        self.cli(reject="stable version")

    def test_replace_refs_ignored(self):
        self.git("commit", "--allow-empty", "-m", "docs: Invalid title")
        self.git("replace", "HEAD", self.first)
        self.cli(V1, reject="lowercase English subject")

    def test_each_type_once(self):
        ids = [self.first]
        for kind in "fix docs perf refactor test build ci chore revert sync".split():
            ids.append(self.commit(kind))
        en, zh, _ = self.cli(V1)
        for doc in en, zh:
            self.assertEqual(doc.count("### "), 11)
            for sha in ids:
                self.assertEqual(doc.count("/commit/" + sha), 1)

    def test_untagged_short_and_optional_body(self):
        self.git("checkout", "--orphan", "new")
        self.git("commit", "--allow-empty", "-m", "feat(boot): initialize device identity")
        self.git("commit", "--allow-empty", "-m", "fix: generate keys once", "-m", "Details in Git.")
        en, zh, body = self.cli()
        self.assertIn("### Added", en)
        self.assertIn("### \u65b0\u589e", zh)
        for doc in en, zh, body:
            self.assertIn("**boot** initialize device identity", doc)
            self.assertIn("generate keys once", doc)
            self.assertNotIn("Details in Git", doc)
            self.assertNotIn("/compare/", doc)

    def test_invalid_unrelated_root(self):
        self.git("checkout", "--orphan", "different")
        self.git("commit", "--allow-empty", "-m", "invalid")
        self.cli(reject="lowercase English subject")
