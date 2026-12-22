#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# For a disposable Ubuntu 24.04 runner.
set -euo pipefail
sudo apt-get update -q
sudo apt-get install -y --no-install-recommends build-essential bc bison flex libssl-dev libelf-dev \
  libgnutls28-dev libncurses-dev libyaml-dev uuid-dev swig python3-dev python3-setuptools \
  python3-cryptography python3-pycryptodome python3-pytest python3-pil python3-jsonschema yamllint python3-yaml device-tree-compiler curl xz-utils \
  fdisk libfdt-dev zlib1g-dev python3-pyelftools kmod cpio rsync pkg-config openssl fakeroot e2fsprogs dosfstools mtools \
  erofs-utils cryptsetup-bin gdisk lz4 zstd squashfs-tools gnupg git-lfs meson libglib2.0-dev
