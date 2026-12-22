#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check release events and write the metadata of a Core62L release."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

if __package__:
    from . import changelog
    from .public_text import contains_identifier
else:
    import changelog
    from public_text import contains_identifier

REPO = "inhandnet/Core62L"
OWNER_ID = "49704703"
BOARD = "core62l"
ROOT = Path(__file__).resolve().parents[1]
NOTES = ROOT / ".github/release-notes.md"


def need(ok, message):
    if not ok:
        raise ValueError(message)


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            value.update(block)
    return value.hexdigest()


def one(folder, pattern):
    found = sorted(folder.glob(pattern))
    need(len(found) == 1 and found[0].is_file() and not found[0].is_symlink(), "expected one " + pattern)
    return found[0]


def event(env):
    """Only the owner can build a commit of master, and a tag must be annotated."""
    version = env["VERSION"]
    changelog.version_key(version)
    need(env["GITHUB_REPOSITORY"] == REPO, "wrong repository")
    need(env["GITHUB_ACTOR_ID"] == OWNER_ID and env["GITHUB_TRIGGERING_ACTOR"] == env["GITHUB_ACTOR"],
         "only the release owner can start or repeat this build")
    head = changelog.git("rev-parse", "HEAD").strip()
    need(env["GITHUB_SHA"] == head, "wrong source commit")
    changelog.git("merge-base", "--is-ancestor", head, "refs/remotes/origin/master")
    if env["GITHUB_EVENT_NAME"] == "push":
        ref = "refs/tags/" + version
        need(env["GITHUB_REF"] == ref, "wrong tag")
        need(changelog.git("cat-file", "-t", ref).strip() == "tag", "use an annotated tag")
        need(changelog.git("rev-parse", ref + "^{commit}").strip() == head, "tag and source differ")
    else:
        need(env["GITHUB_EVENT_NAME"] == "workflow_dispatch", "unsupported event")
    changelog.history(version, "HEAD")
    return head


def checksums(folder):
    names = sorted(p.name for p in folder.iterdir() if p.name not in ("SHA256SUMS", "release-body.md"))
    (folder / "SHA256SUMS").write_text("".join(f"{digest(folder / n)}  {n}\n" for n in names))


def kernel_version():
    text = (next((ROOT / "board-support").glob("ti-linux-kernel-*")) / "Makefile").read_text()
    return ".".join(re.search(rf"^{key} = (\d+)$", text, re.M)[1] for key in ("VERSION", "PATCHLEVEL", "SUBLEVEL"))


def assets(version, folder, raw_size):
    commit = changelog.git("rev-parse", "HEAD").strip()
    history = changelog.history(version, "HEAD")
    base = f"https://github.com/{REPO}/releases/download/{version}/"

    def item(path):
        need(path.stat().st_size < 1 << 31, "asset too large for a release")
        return {"name": path.name, "url": base + path.name, "bytes": path.stat().st_size, "sha256": digest(path)}

    data = {
        "schemaVersion": 1, "board": BOARD, "version": version,
        "source": {"repository": REPO, "commit": commit, "tag": version},
        "os": {"name": "Debian", "codename": "trixie", "desktop": "server", "kernel": kernel_version()},
        "image": {**item(one(folder, f"Core62L-SDFLASH-{version}-*.img.xz")), "compression": "xz",
                  "uncompressedBytes": raw_size, "minimumCardBytes": 1_000_000_000},
        "burn": item(one(folder, f"Core62L-BURN-{version}-*.img.xz")),
        "update": item(one(folder, f"Core62L-{version}.raucb")),
        "packages": item(one(folder, f"Core62L-{version}-packages.tsv")),
        "checksums": base + "SHA256SUMS",
        "changelog": {lang: f"{base}CHANGELOG.{lang}.md" for lang in ("en", "zh")},
        "validation": {"build": True, "imageStructure": True, "hardwareBootTest": False},
        "history": history,
    }
    (folder / "release.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    body = folder / "release-body.md"
    body.write_text(NOTES.read_text().replace("@VERSION@", version).rstrip() + "\n\n" + body.read_text())
    checksums(folder)


def finalize(version, folder, image, tested, untested):
    """Record the board test of the exact release image."""
    path = folder / "release.json"
    data = json.loads(path.read_text())
    sums = dict(reversed(line.split("  ", 1)) for line in (folder / "SHA256SUMS").read_text().splitlines())
    need(sums["release.json"] == digest(path), "release.json differs from the checksums")
    need(data["version"] == version and data["image"]["sha256"] == sums[data["image"]["name"]], "release identity")
    need(re.fullmatch("[a-f0-9]{64}", image) and image == data["image"]["sha256"],
         "the tested image is not the release image")
    lists = [[x.strip() for x in text.split(",") if x.strip()] for text in (tested, untested)]
    need(lists[0], "list the tests that passed")
    need(not contains_identifier(tested + "\n" + untested), "remove device and personal identifiers")
    report = {"schemaVersion": 1, "board": BOARD, "version": version, "commit": data["source"]["commit"],
              "imageSha256": image, "passed": lists[0], "notTested": lists[1]}
    (folder / "validation.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    base = data["checksums"].rsplit("/", 1)[0]
    data["validation"].update(hardwareBootTest=True, hardware={"report": base + "/validation.json"})
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    sums.update({name: digest(folder / name) for name in ("release.json", "validation.json")})
    (folder / "SHA256SUMS").write_text("".join(f"{sums[name]}  {name}\n" for name in sorted(sums)))
    section = "\n## Board test\n\nPassed: " + ", ".join(lists[0]) + ".\n"
    if lists[1]:
        section += "\nNot tested: " + ", ".join(lists[1]) + ".\n"
    (folder / "validation.md").write_text(section)


def remote(folder, release, draft=True):
    """Compare every listed file with the digests reported by GitHub."""
    data = json.loads(release.read_text())
    need(data["draft"] is draft, "unexpected release state")
    found = {a["name"]: a for a in data["assets"]}
    sums = dict(reversed(line.split("  ", 1)) for line in (folder / "SHA256SUMS").read_text().splitlines())
    sums["SHA256SUMS"] = digest(folder / "SHA256SUMS")
    need(set(found) == set(sums), "unexpected or missing release files")
    for name, value in sums.items():
        need(found[name]["state"] == "uploaded" and found[name].get("digest") == "sha256:" + value,
             "remote checksum mismatch: " + name)
    print(f"All {len(sums)} release files match.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("event", "assets", "finalize", "remote"))
    parser.add_argument("--version")
    parser.add_argument("--folder", type=Path)
    parser.add_argument("--raw-size", type=int)
    parser.add_argument("--release", type=Path)
    args = parser.parse_args()
    if args.action == "event":
        print("Validated", os.environ["VERSION"], "at", event(os.environ))
    elif args.action == "assets":
        assets(args.version, args.folder, args.raw_size)
    elif args.action == "finalize":
        finalize(args.version, args.folder, *(os.environ[k] for k in ("IMAGE_SHA256", "TESTED", "NOT_TESTED")))
    else:
        remote(args.folder, args.release)


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, subprocess.CalledProcessError) as exc:
        sys.exit(f"Release: {exc}")
