# SPDX-License-Identifier: Apache-2.0
"""Offline tests using synthetic messages and Git responses."""
import subprocess
import unittest
from unittest.mock import patch

from scripts import commit_policy as cp

TITLE = "fix(image): preserve file ownership"
ZH = "\u4fee\u590d\u6587\u4ef6\u5c5e\u4e3b"
MESSAGE = TITLE + "\n\nMessage:\n  en: Preserve ownership.\n  zh: " + ZH + "\n"
A, B, C = "a" * 40, "b" * 40, "c" * 40


class TestPolicy(unittest.TestCase):
    def test_normal(self):
        data = cp.parse_message(MESSAGE)
        self.assertEqual(data["messages"]["zh"], ZH)
        self.assertEqual(data["scope"], "image")
        self.assertFalse(data["breaking"])

    def test_types(self):
        for kind in "feat fix docs perf refactor test build ci chore revert sync".split():
            self.assertEqual(cp.check_title(kind + ": update")["type"], kind)

    def test_breaking(self):
        self.assertTrue(cp.check_title("feat(sys/boot)!: update")["breaking"])

    def test_boundaries(self):
        cp.check_title("fix: " + "x" * 67)
        cp.parse_message(MESSAGE.replace("Preserve ownership.", "x" * 500))

    def test_yaml_multiline(self):
        data = cp.parse_message(MESSAGE.replace("Preserve ownership.", ">-\n    Keep\n    ownership."))
        self.assertEqual(data["messages"]["en"], "Keep ownership.")

    def test_all_commits(self):
        rows = f"{B} {A}\n{C} {B}\n"
        with patch.object(cp, "git", side_effect=[rows, MESSAGE, MESSAGE]) as git:
            self.assertEqual(cp.check_range(A, C), [B, C])
            self.assertEqual(git.call_args_list[0].args[-1], A + ".." + C)
            self.assertEqual(git.call_args_list[1].args[-1], B)
            self.assertEqual(git.call_args_list[2].args[-1], C)

    def test_second_invalid(self):
        with patch.object(cp, "git", side_effect=[f"{B} {A}\n{C} {B}", MESSAGE, "bad"]):
            with self.assertRaisesRegex(ValueError, C[:12]):
                cp.check_range(A, C)

    def test_merge(self):
        with patch.object(cp, "git", return_value=f"{C} {B} {A}"):
            with self.assertRaisesRegex(ValueError, "Rebase"):
                cp.check_range(A, C)

    def test_invalid_endpoints(self):
        for left, right in [("0" * 40, B), (A, "invalid"), (B, "--help"), (B, "0"*40)]:
            with self.assertRaisesRegex(ValueError, "full commit IDs"):
                cp.check_range(left, right)

    def test_missing_history(self):
        with patch.object(cp, "git", side_effect=subprocess.CalledProcessError(128, "git")):
            with self.assertRaises(subprocess.CalledProcessError):
                cp.check_range(A, B)

    def test_empty(self):
        with patch.object(cp, "git", return_value=""):
            with self.assertRaisesRegex(ValueError, "No commits"):
                cp.check_range(A, A)


def reject(label, check, value):
    def invalid(self):
        with self.assertRaises(ValueError):
            check(value)
    setattr(TestPolicy, "test_reject_" + label, invalid)


for name, title in {
    "type": "unknown: change",
    "capital": "fix: Change",
    "non_ascii": TITLE + ZH,
    "empty": "",
    "period": TITLE + ".",
    "length": "fix: " + "x"*68,
    "scope": "fix(Invalid): change",
    "newline": TITLE + "\nfix: another",
    "control": TITLE + "\t",
    "private_title": TITLE + " " + ".".join(["10", "0", "0", "1"]),
}.items():
    reject(name, cp.check_title, title)

for name, message in {
    "blank_line": MESSAGE.replace("\n\n", "\n"),
    "duplicate_language": MESSAGE + "  zh: " + ZH,
    "duplicate_mapping": MESSAGE + "Message: {}",
    "extra_mapping": MESSAGE + "Other: {}",
    "missing_language": MESSAGE.split("  zh:")[0],
    "wrong_language": MESSAGE.replace(ZH, "English"),
    "english": MESSAGE.replace("Preserve", ZH),
    "empty_en": MESSAGE.replace("Preserve ownership.", "''"),
    "boolean": MESSAGE.replace("Preserve ownership.", "false"),
    "size": MESSAGE.replace("Preserve ownership.", "x"*501),
    "list": MESSAGE.replace("Preserve ownership.", "[one, two]"),
    "malformed": MESSAGE + "[",
    "private_body": MESSAGE + "# " + ".".join(["192", "168", "0", "1"]),
    "private_escaped": MESSAGE.replace("Preserve ownership.", r'"Use 172\x2e16.1.2"'),
}.items():
    reject(name, cp.parse_message, message)


class PublicMetadata(unittest.TestCase):
    def test_remove_identifiers(self):
        for sample in ('serial number: abcd', 'x@example.invalid', 'hostname=demo',
                       'device.local', '00:00:5e:00:53:01', '/home/sample/dev'):
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                cp.check_title('fix: remove ' + sample)
            with self.subTest(sample=sample), self.assertRaises(ValueError):
                cp.parse_message(MESSAGE + ' ' + sample)

    def test_interface_and_feature_names(self):
        cp.check_title('fix: enable serial console on the development board')
        cp.parse_message(MESSAGE.replace('ownership.', 'serial number handling.'))


class ShortCommits(unittest.TestCase):
    def test_short_and_optional_body(self):
        for msg in (TITLE, TITLE + "\n\nExplain the impact.\n"):
            self.assertEqual(cp.parse_message(msg)["messages"],
                             {"zh": "preserve file ownership", "en": "preserve file ownership"})

    def test_private_body(self):
        with self.assertRaises(ValueError):
            cp.parse_message(TITLE + "\n\nSee demo@example.invalid")

    def test_no_coauthor_trailer(self):
        with self.assertRaisesRegex(ValueError, 'co-author'):
            cp.parse_message(TITLE + "\n\nCo-Authored-By: sample")

    def test_no_control(self):
        with self.assertRaisesRegex(ValueError, 'control'):
            cp.parse_message(TITLE + "\n\nChange\x00details")

    def test_disconnected_range(self):
        with patch.object(cp, "git", return_value=f"{C} {B}"):
            with self.assertRaisesRegex(ValueError, "Rebase"):
                cp.check_range(A, C)
