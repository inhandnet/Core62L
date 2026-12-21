#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Package local Core62L artifacts using an independent build and test receipt.

Run in a full trusted Git checkout, with tags and stable input directories.
The command neither obtains artifacts nor tests hardware, signs or publishes.
See tests/test_package_release.py for a synthetic example of the input layout.
"""
import argparse
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile

if __package__:
    from . import changelog, check_release as verify
else:
    import changelog
    import check_release as verify

check, field = verify.check, verify.field
REPORT, LIST, OFFER = "validation.json", "packages.tsv", "SOURCE-OFFER.md"
BLOCK = verify.BLOCK


def identity(lock):
    tag = field(lock, "tag")
    commit = field(lock, "commit")
    check(isinstance(tag, str) and verify.TAG.fullmatch(tag), "stable version")
    check(isinstance(commit, str) and re.fullmatch("[0-9a-f]{40}", commit), "full commit")
    check(field(lock, "board") == verify.BOARD, "wrong board")
    for flag in ("build", "imageStructure", "hardwareBootTest"):
        check(field(lock, flag) is True, "unconfirmed " + flag)
    kernel = field(lock, "kernel")
    check(isinstance(kernel, str) and re.fullmatch("[A-Za-z0-9._+~-]+", kernel), "kernel release")
    return tag, commit


def pinned_tag(ref, commit):
    try:
        obj = changelog.git("show-ref", "--hash", "--verify", ref).strip()
    except subprocess.CalledProcessError:
        raise verify.Missing("missing local version tag") from None
    check(changelog.git("cat-file", "-t", obj).strip() == "tag", "annotated tag required")
    target = changelog.git("rev-parse", "--verify", obj + "^{commit}").strip()
    check(target == commit, "tag and receipt commit differ")
    return obj


def copy_asset(source, destination):
    """Stream one standalone file and hash the bytes being packaged."""
    info = source.lstat()
    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "standalone payload file required")
    fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    digest = hashlib.sha256()
    with os.fdopen(fd, "rb") as stream, destination.open("xb") as out:
        check(os.path.samestat(info, os.fstat(fd)), "payload changed")
        while chunk := stream.read(BLOCK):
            out.write(chunk)
            digest.update(chunk)
        check(out.tell() == info.st_size > 0, "empty or changed payload file")
    return digest.hexdigest()


def validate_documents(assets):
    # Format only. Licensing and the scope of the source offer require review.
    data = verify.read(assets, LIST, limit=64 * BLOCK).decode("utf-8")
    width = None
    for line in data.splitlines():
        cells = line.split("\t")
        if width is None:
            width = len(cells)
        check(len(cells) == width >= 2 and all(c.strip() and c.isprintable() for c in cells),
              "invalid packages.tsv")
    check(width is not None, "empty packages.tsv")
    text = verify.read(assets, OFFER, limit=2 * BLOCK).decode("utf-8")
    check(text.strip() and "\0" not in text, "invalid source offer")


def manifest(lock, history, assets, digests, image, sbom):
    tag = lock["tag"]
    prefix = f"{changelog.URL}/releases/download/{tag}/"
    size = verify.number(field(lock, "uncompressedBytes"), "decoded size")
    report = verify.decode(verify.read(assets, REPORT, limit=2 * BLOCK))
    tests = field(report, "tests")
    check(isinstance(tests, list) and tests, "test list")
    check(all(field(t, "result") == "passed" for t in tests), "unsuccessful test result")
    counts = {"passed": len(tests), "failed": 0, "skipped": 0}
    document = verify.decode(verify.read(assets, sbom, limit=64 * BLOCK))
    packages = field(document, "packages")
    check(isinstance(packages, list) and packages, "invalid SPDX packages")
    rootfs = field(lock, "rootfs")

    def asset(name):
        return {"name": name, "url": prefix + name, "sha256": digests[name]}

    return {
        "schemaVersion": 1, "board": lock["board"], "version": tag,
        "source": {"repository": verify.REPO, "tag": tag, "commit": lock["commit"]},
        "os": {"name": "Debian", "codename": "trixie", "desktop": "console",
               "kernel": lock["kernel"]},
        "image": {**asset(image), "compression": "xz", "bytes": (assets / image).stat().st_size,
                  "uncompressedBytes": size, "minimumCardBytes": lock.get("minimumCardBytes", size)},
        "sbom": {**asset(sbom), "format": "SPDX-2.3", "packages": len(packages)},
        "rootfs": {k: field(rootfs, k) for k in ("file", "sha256")},
        "packageList": asset(LIST), "sourceOffer": asset(OFFER),
        "checksums": prefix + "SHA256SUMS",
        "history": history,
        "changelog": {k: prefix + f"CHANGELOG.{k}.md" for k in ("en", "zh")},
        "validation": {
            "build": lock["build"], "imageStructure": lock["imageStructure"],
            "hardwareBootTest": lock["hardwareBootTest"],
            "hardware": {"result": "passed", "report": prefix + REPORT,
                         "sha256": digests[REPORT], "tests": counts},
        },
    }


def package(inputs, payload, output):
    for folder in (inputs, payload):
        check(not folder.is_symlink(), "input directory must not be a symlink")
        if not folder.is_dir():
            raise verify.Missing("input and payload directories required")
        check(not output.resolve().is_relative_to(folder.resolve()), "output nested in source")
    check(not os.path.samefile(inputs, payload), "separate directories required")
    check(not os.path.lexists(output), "output must be a new directory")
    receipt = verify.read(inputs, "expected.json", limit=BLOCK)
    lock = verify.decode(receipt)
    tag, commit = identity(lock)
    image, sbom = (f"{verify.BOARD}-{tag}.{ext}" for ext in ("img.xz", "spdx.json"))
    required = {image, sbom, REPORT, LIST, OFFER}
    found = {p.name for p in payload.iterdir()}
    check(not found - required, "unexpected payload files")
    if required - found:
        raise verify.Missing("missing payload: " + ", ".join(sorted(required - found)))

    ref = "refs/tags/" + tag
    tag_object = pinned_tag(ref, commit)
    history = changelog.history(tag, ref)
    check(history[0]["commit"] == commit, "release history mismatch")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        stage = Path(tmp) / "candidate"
        changelog.generate(tag, ref, stage)
        assets = stage / "assets"
        assets.mkdir()
        digests = {}
        for lang in ("en", "zh"):
            name = f"CHANGELOG.{lang}.md"
            (stage / name).rename(assets / name)
            digests[name] = verify.read(assets, name)[0]
        for name in sorted(required):
            digests[name] = copy_asset(payload / name, assets / name)
        validate_documents(assets)
        release = manifest(lock, history, assets, digests, image, sbom)
        data = (json.dumps(release, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode()
        (assets / "release.json").write_bytes(data)
        digests["release.json"] = hashlib.sha256(data).hexdigest()
        sums = "".join(f"{digests[name]}  {name}\n" for name in sorted(digests))
        (assets / "SHA256SUMS").write_bytes(sums.encode("ascii"))

        result = verify.inspect(assets, inputs)
        check(verify.read(inputs, "expected.json", limit=BLOCK) == receipt, "receipt changed")
        check(pinned_tag(ref, commit) == tag_object, "version tag changed")
        check(not os.path.lexists(output), "output must be a new directory")
        stage.rename(output)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("inputs", "payload", "output"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    report = {"scope": "local consistency only", "publication_authorized": False,
              "signature": "INCONCLUSIVE", "board_execution": "INCONCLUSIVE",
              "github_release": "INCONCLUSIVE"}
    try:
        report.update(package(args.inputs, args.payload, args.output))
        status, rc = "PASS", 0
    except verify.Missing as exc:
        status, rc, report["reason"] = "BLOCKED", 2, str(exc)
    except (verify.Invalid, ValueError) as exc:
        status, rc, report["reason"] = "FAIL", 1, str(exc)
    except (OSError, subprocess.CalledProcessError, lzma.LZMAError) as exc:
        status, rc, report["reason"] = "FAIL", 1, type(exc).__name__
    print(json.dumps({"local": status, **report}))
    return rc


if __name__ == "__main__":
    sys.exit(main())
