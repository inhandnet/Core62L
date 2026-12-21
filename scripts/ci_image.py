#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build one local development image and its inventory. Never upload artifacts."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
LOCK = HERE.parent / "rootfs/input.lock"
RELEASES = "https://github.com/inhandnet/Core62L/releases/download"


def fetch(cfg, directory):
    stamp = cfg["snapshot_utc"]
    if not (re.fullmatch(r"[0-9]{8}T[0-9]{6}Z", stamp)
            and cfg["input_tag"] == "build-input-" + stamp
            and cfg["file"] == f"debian13-arm64-{stamp}.tar.xz"
            and re.fullmatch(r"[0-9a-f]{64}", cfg["sha256"])
            and type(cfg["bytes"]) is int and 0 < cfg["bytes"] < 2**31):
        raise ValueError("invalid Debian input lock")
    archive = directory / cfg["file"]
    url = f"{RELEASES}/{cfg['input_tag']}/{cfg['file']}"
    with archive.open("xb") as target:
        subprocess.run(["curl", "-q", "--fail", "--silent", "--show-error",
                        "--location", "--proto", "=https", "--proto-redir", "=https",
                        "--max-filesize", str(cfg["bytes"]), "--connect-timeout", "30",
                        "--max-time", "900", url], stdout=target, check=True)
    with archive.open("rb") as src:
        if (archive.stat().st_size != cfg["bytes"] or
                hashlib.file_digest(src, "sha256").hexdigest() != cfg["sha256"]):
            raise ValueError("download digest or length mismatch")
    return archive


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--components", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument("--rootfs", type=Path, help="already downloaded locked input")
    choice.add_argument("--download", action="store_true", help="fetch the pinned build input")
    args = parser.parse_args()
    if args.output.exists() or args.output.is_symlink():
        parser.error("output path already exists")
    python = [sys.executable, "-IB"]
    with tempfile.TemporaryDirectory() as tmp:
        source = fetch(json.loads(LOCK.read_bytes()), Path(tmp)) if args.download else args.rootfs
        subprocess.run([*python, HERE / "build_image.py", "--rootfs", source,
                        "--components", args.components, "--output", args.output], check=True)
    subprocess.run([*python, HERE / "sbom.py", args.output], check=True)


if __name__ == "__main__":
    main()
