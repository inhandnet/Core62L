#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Generate bilingual Core62L release notes from a complete, tagged Git checkout."""
import argparse
from pathlib import Path
import re
import subprocess
import sys

if __package__:
    from .commit_policy import git as policy_git, parse_message, policy
else:
    from commit_policy import git as policy_git, parse_message, policy

URL = "https://github.com/inhandnet/Core62L"
LICENSE_ROOT = "0e7587f58b1a756f7495d2edbb2077cc2bcfff7e"
VERSION = re.compile(r"V(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
GROUPS = {
    "feat": ("Added", "\u65b0\u589e"), "fix": ("Fixed", "\u4fee\u590d"),
    "perf": ("Performance", "\u6027\u80fd"), "docs": ("Documentation", "\u6587\u6863"),
    "refactor": ("Refactoring", "\u91cd\u6784"), "test": ("Tests", "\u6d4b\u8bd5"),
    "build": ("Build", "\u6784\u5efa"), "ci": ("Automation", "\u81ea\u52a8\u5316"),
    "chore": ("Maintenance", "\u7ef4\u62a4"), "revert": ("Reverted", "\u56de\u9000"),
    "sync": ("Synchronization", "\u540c\u6b65"),
}


def git(*args):
    return policy_git(*args)


def version_key(tag):
    match = VERSION.fullmatch(tag)
    if not match:
        raise ValueError("Expected a stable version Vx.y.z")
    return tuple(map(int, match.groups()))


def versions(version, target):
    """Resolve each release tag directly to a commit. Ignore build input tags."""
    tags = {}
    fmt = "%(refname:strip=2) %(objecttype) %(tag) %(*objecttype) %(*objectname)"
    for row in git("for-each-ref", "--format=" + fmt, "refs/tags").splitlines():
        name, kind, label, obj, sha = row.split(" ")
        if not re.match(r"[Vv]|[0-9]+\.[0-9]+\.[0-9]+", name):
            continue
        version_key(name)
        if kind != "tag" or label != name or obj != "commit":
            raise ValueError("Expected an annotated version tag pointing directly to a commit")
        tags[name] = sha
    if version is not None:
        key = version_key(version)
        if any(version_key(t) > key for t in tags):
            raise ValueError("A newer release already exists")
        if tags.get(version, target) != target:
            raise ValueError("Version tag does not match the source commit")
        tags[version] = target
    result = [(name, tags[name]) for name in sorted(tags, key=version_key)]
    if version is None:
        result.append((None, target))
    return result


def commits(target):
    """Read all messages in one call. NUL delimiters preserve multiline bodies."""
    fields = git("log", "--no-show-signature", "--no-notes", "--no-decorate", "--reverse", "-z",
                 "--format=%H%x00%P%x00%cs%x00%B", target, "--").split("\0")
    if fields.pop() or not fields or len(fields) % 4:
        raise ValueError("Incomplete commit history")
    config = policy()
    result = []
    previous = ""
    for idx in range(0, len(fields), 4):
        sha, parents, date, message = fields[idx:idx + 4]
        if parents != previous:
            raise ValueError("Expected a linear commit history without merges")
        previous = sha
        if sha == LICENSE_ROOT and not parents:
            result.append((sha, date, None))
            continue
        try:
            item = parse_message(message, config)
            if item["type"] not in GROUPS:
                raise ValueError("Missing changelog group")
        except ValueError as exc:
            raise ValueError(f"{sha[:12]}: {exc}") from exc
        result.append((sha, date, item))
    return result


def notes(items, lang, index, previous, endpoint):
    sections = []
    for kind, names in GROUPS.items():
        lines = []
        for sha, _, item in items:
            if item["type"] != kind:
                continue
            breaking = ("**BREAKING** ", "**\u4e0d\u517c\u5bb9\u53d8\u66f4** ")[index] if item["breaking"] else ""
            scope = f'**{item["scope"]}** ' if item["scope"] else ""
            text = re.sub(r"([\\\x60*_{}\[\]()#+.!|<>~@&])", r"\\\1", item["messages"][lang])
            lines.append(f"- {breaking}{scope}{text} ([{sha[:8]}]({URL}/commit/{sha}))")
        if lines:
            sections.append(f"### {names[index]}\n\n" + "\n".join(lines))
    if not sections:
        return ("No unreleased changes.", "\u6682\u65e0\u672a\u53d1\u5e03\u7684\u53d8\u66f4\u3002")[index]
    if previous:
        title = ("Full comparison", "\u5b8c\u6574\u6bd4\u8f83")[index]
        sections.append(f"[{title}]({URL}/compare/{previous}...{endpoint})")
    return "\n\n".join(sections)


def history(version, ref):
    if not ref or ref.startswith("-"):
        raise ValueError("Invalid source reference")
    if git("rev-parse", "--is-shallow-repository").strip() != "false":
        raise ValueError("Fetch full history and tags before generating notes")
    target = git("rev-parse", "--verify", "--end-of-options", ref + "^{commit}").strip()
    releases = versions(version, target)
    rows = commits(target)
    positions = {row[0]: idx for idx, row in enumerate(rows)}
    result = []
    start, previous = 0, None
    for tag, source in releases:
        if source not in positions or positions[source] + 1 < start:
            raise ValueError("Release tags must follow a single ancestry in version order")
        end = positions[source] + 1
        items = [row for row in rows[start:end] if row[2] is not None]
        if not items and tag is not None:
            raise ValueError("No changes for this release")
        summaries = {lang: notes(items, lang, index, previous, tag or target)
                     for index, lang in enumerate(("en", "zh"))}
        result.append({"version": tag, "date": rows[end - 1][1], "commit": source,
                       "url": f"{URL}/releases/tag/{tag}" if tag else None, "notes": summaries})
        previous, start = tag, end
    return list(reversed(result))


def generate(version, ref, output):
    entries = history(version, ref)
    files = {}
    for index, lang in enumerate(("en", "zh")):
        title = ("Changelog", "\u66f4\u65b0\u65e5\u5fd7")[index]
        preview = ("Unreleased", "\u5c1a\u672a\u53d1\u5e03")[index]
        sections = [f"# {title}"]
        for entry in entries:
            heading = entry["version"] or preview
            sections.append(f'## {heading} \u2014 {entry["date"]}\n\n{entry["notes"][lang]}')
        files[f"CHANGELOG.{lang}.md"] = "\n\n".join(sections) + "\n"
    latest = entries[0]["notes"]
    body = (f"## Core62L {version or 'Unreleased'}\n\n{latest['en']}\n\n"
            f"<details>\n<summary>\u4e2d\u6587</summary>\n\n{latest['zh']}\n\n</details>\n")
    if version:
        base = f"{URL}/releases/download/{version}"
        body += (f"\n[Full changelog]({base}/CHANGELOG.en.md) \u00b7 "
                 f"[\u5b8c\u6574\u66f4\u65b0\u65e5\u5fd7]({base}/CHANGELOG.zh.md)\n")
    files["release-body.md"] = body
    output.mkdir(parents=True, exist_ok=False)
    for name, content in files.items():
        with (output / name).open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(content)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--version", help="Stable version Vx.y.z")
    mode.add_argument("--preview", action="store_true", help="Show unreleased changes")
    parser.add_argument("--ref", default="HEAD")
    parser.add_argument("--output", type=Path, required=True, help="New output directory")
    args = parser.parse_args()
    generate(args.version, args.ref, args.output)


if __name__ == "__main__":
    try:
        main()
    except FileExistsError:
        sys.exit("Changelog: output must be a new directory")
    except (OSError, subprocess.CalledProcessError):
        sys.exit("Changelog: cannot read Git history or write output")
    except ValueError as exc:
        sys.exit(f"Changelog: {exc}")
