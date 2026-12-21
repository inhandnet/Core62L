#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build a fresh, versioned Core62L SD candidate locally. Never publish or sign."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import build_image
import check_image as image


def source(root):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root).strip()

    head = git("rev-parse", "--verify", "HEAD^{commit}").decode("ascii")
    image.require(not git("status", "--porcelain", "--untracked-files=all")
                  and not git("ls-files", "--others"), "use a clean, dedicated checkout")
    return head


def destination(root, path):
    image.require(not path.is_symlink() and not path.exists()
                  and not path.resolve().is_relative_to(root), "new output outside the checkout required")
    return path.resolve()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--toolchain", type=Path, required=True, help="original Arm compiler archive")
    parser.add_argument("--rootfs", type=Path, required=True, help="locked Debian archive")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    image.require(os.getuid() != 0 and os.geteuid() != 0, "unprivileged user only")
    os.umask(0o077)
    output = destination(ROOT, args.output)
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LC_ALL": "C.UTF-8",
           "TZ": "UTC", "PYTHONDONTWRITEBYTECODE": "1", "HOME": str(output / "home")}
    for key in ("JOBS", "CORE62L_FIXTURE_CACHE", "https_proxy", "HTTPS_PROXY", "NO_PROXY"):
        if key in os.environ:
            env[key] = os.environ[key]
    if "CORE62L_FIXTURE_CACHE" in env:
        env["CORE62L_FIXTURE_CACHE"] = str(Path(env["CORE62L_FIXTURE_CACHE"]).resolve(strict=True))
    os.environ.clear()
    os.environ.update(env)
    commit = source(ROOT)
    identity = (args.version, commit)
    image.identity(identity)
    compiler = args.toolchain.resolve(strict=True)
    rootfs = args.rootfs.resolve(strict=True)
    image.require(compiler.is_file() and rootfs.is_file(), "regular input archives required")
    output.mkdir(mode=0o700)
    (output / "home").mkdir()
    build = output / "components"
    disk = output / "image"
    gcc = subprocess.check_output(["bash", HERE / "setup-toolchain.sh", output / "compiler",
                                   compiler], cwd=ROOT, text=True).strip()
    image.require(gcc.endswith("aarch64-none-linux-gnu-gcc"), "compiler prefix")
    subprocess.run(["bash", HERE / "build-bsp.sh"], cwd=ROOT, check=True,
                   env=dict(env, CROSS_COMPILE=gcc[:-3], OUT=str(build)))
    subprocess.run(["sha256sum", "--check", "--quiet", "components.sha256"], cwd=build, check=True)
    image.require(source(ROOT) == commit, "source changed during build")
    build_image.assemble(build, rootfs, disk, identity)
    subprocess.run([sys.executable, "-IB", HERE / "sbom.py", disk, "--version", args.version],
                   cwd=ROOT, check=True)
    image.require(source(ROOT) == commit, "source changed during assembly")
    report = json.loads(image.read(disk / "verified.json", image.MIB))
    name = f"core62l-{args.version}.img.xz"
    image.require(report["candidate"] == args.version and report["sourceCommit"] == commit
                  and report["hardwareBootTest"] is False and report["imageStructure"] is True,
                  "candidate receipt")
    with (output / "candidate.sha256").open("x") as out:
        out.write(f"{report['sha256'][name]}  image/{name}\n")
    print("Candidate", name, commit, "pending board tests, signature and approval")


if __name__ == "__main__":
    main()
