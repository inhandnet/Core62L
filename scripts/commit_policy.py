#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Validate Core62L commit messages and PR titles locally or in CI."""
import argparse
from pathlib import Path

if __package__:
    from .public_text import contains_identifier
else:
    from public_text import contains_identifier
import re
import subprocess
import sys

import yaml

ROOT = Path(__file__).resolve().parents[1]
SUBJECT = re.compile(r"([a-z]+)(?:\(([a-z0-9][a-z0-9/-]*)\))?(!)?: ([a-z].*)")
PRIVATE = re.compile(
    r"(?<![\d.])(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))"
    r"(?:\.\d{1,3}){2}(?!\d|\.\d)"
)


class Loader(yaml.SafeLoader):
    """Accept only unique string keys, including in nested mappings."""

    def construct_mapping(self, node, deep=False):
        values = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=True)
            if not isinstance(key, str) or key in values:
                raise ValueError("Use unique string keys")
            values[key] = self.construct_object(value_node, deep=deep)
        return values


def load_yaml(text):
    try:
        return yaml.load(text, Loader=Loader)
    except (yaml.YAMLError, RecursionError, ValueError) as exc:
        raise ValueError("Invalid YAML or duplicate mapping key") from exc


def policy():
    return load_yaml((ROOT / ".github/commit-policy.yml").read_text(encoding="utf-8"))


def check_public(text):
    if contains_identifier(text):
        raise ValueError('Remove device and personal identifiers')
    if PRIVATE.search(text):
        raise ValueError("Remove private network addresses")


def check_title(title, config=None):
    config = config or policy()
    match = SUBJECT.fullmatch(title)
    if not match or match[1] not in config["types"]:
        raise ValueError("Use a known type and a lowercase English subject")
    if not title.isascii() or not title.isprintable():
        raise ValueError("Use printable ASCII in the subject")
    if title.endswith((".", " ")) or len(title) > config["header_max_length"]:
        raise ValueError("Check subject length and remove a trailing period or space")
    check_public(title)
    return {"type": match[1], "scope": match[2], "breaking": bool(match[3])}


def parse_message(text, config=None):
    config = config or policy()
    lines = text.splitlines()
    if any(not c.isprintable() and c not in "\n\t" for c in text.replace("\r\n", "\n")):
        raise ValueError("Remove control characters from the commit")
    result = check_title(lines[0] if lines else "", config)
    if len(lines) > 1 and lines[1].strip():
        raise ValueError("Separate the subject and body with a blank line")
    check_public(text)
    body = "\n".join(lines[2:])
    if re.search(r"(?im)^\s*co-authored-by\s*:", body):
        raise ValueError("Remove co-author trailers")
    # Short commits and ordinary prose use just the English subject in both logs.
    if not re.search(r"(?im)^\s*Message\s*:", body):
        result["messages"] = dict.fromkeys(("en", "zh"), lines[0].split(": ", 1)[1])
        return result
    data = load_yaml(body)
    key = config["body_key"]
    if not isinstance(data, dict) or set(data) != {key}:
        raise ValueError("The body must contain one Message mapping")
    messages = data[key]
    if not isinstance(messages, dict) or set(messages) != set(config["required_languages"]):
        raise ValueError("Message must contain exactly en and zh")
    for lang, value in messages.items():
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= config["summary_max_length"]:
            raise ValueError(f"Check the length and type of Message.{lang}")
        if any(ord(c) < 32 and c not in "\n\t" for c in value):
            raise ValueError("Remove control characters from summaries")
        check_public(value)
    han = r"[\u4e00-\u9fff]"
    if not re.search(r"[A-Za-z]", messages["en"]) or re.search(han, messages["en"]):
        raise ValueError("Write Message.en in English")
    if not re.search(han, messages["zh"]):
        raise ValueError("Write Message.zh in Chinese")
    result["messages"] = {k: " ".join(v.split()) for k, v in messages.items()}
    return result


def git(*args):
    return subprocess.check_output(["git", "--no-replace-objects", *args], encoding="utf-8", stderr=subprocess.PIPE)


def check_range(base, head):
    for ref in (base, head):
        if not re.fullmatch(r"[0-9a-f]{40}", ref) or ref == "0" * 40:
            raise ValueError("Use two existing full commit IDs")
    rows = git("rev-list", "--reverse", "--parents", f"{base}..{head}").splitlines()
    if not rows:
        raise ValueError("No commits found in the supplied range")
    commits = []
    config = policy()
    for row in rows:
        commit, *parents = row.split()
        if parents != [commits[-1] if commits else base]:
            raise ValueError("Rebase the proposed commits onto the current base")
        try:
            parse_message(git("show", "--no-show-signature", "-s", "--format=%B", commit), config)
        except ValueError as exc:
            raise ValueError(f"{commit[:12]}: {exc}") from exc
        commits.append(commit)
    if commits[-1] != head:
        raise ValueError("Incomplete commit range")
    return commits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--file", type=Path)
    mode.add_argument("--title")
    mode.add_argument("--range", nargs=2, metavar=("BASE_SHA", "HEAD_SHA"))
    args = parser.parse_args()
    if args.file is not None:
        parse_message(args.file.read_text(encoding="utf-8"))
    elif args.title is not None:
        check_title(args.title)
    else:
        print(f"Validated {len(check_range(*args.range))} commits")


if __name__ == "__main__":
    try:
        main()
    except (OSError, UnicodeError, subprocess.CalledProcessError):
        sys.exit("Could not read UTF-8 input or Git history")
    except ValueError as exc:
        sys.exit(f"Commit policy: {exc}")
