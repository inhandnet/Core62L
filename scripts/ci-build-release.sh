#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Build the release files from a clean checkout on a disposable GitHub runner.
set -euo pipefail
[[ ${GITHUB_ACTIONS:-} == true && ${RUNNER_ENVIRONMENT:-} == github-hosted ]] ||
    { echo 'Use a disposable GitHub-hosted runner.' >&2; exit 1; }
[[ $# == 1 && $1 =~ ^V(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || exit 2
export VER=$1
# Free space on this virtual machine only.
for sdk in /usr/local/lib/android /usr/share/dotnet /opt/ghc; do
    if [[ -d $sdk && ! -L $sdk ]]; then sudo rm -rf -- "$sdk"; fi
done
df -h "$RUNNER_TEMP"
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
git lfs pull --include filesystem/debian/debian13-arm64-base.tar.zst
gcc=$(bash scripts/setup-toolchain.sh "$RUNNER_TEMP/compiler")
export CROSS_COMPILE=${gcc%gcc}
RAUC=$(bash scripts/setup-rauc.sh "$RUNNER_TEMP/rauc")
JOBS=$(nproc)
SOURCE_DATE_EPOCH=$(git show -s --format=%ct HEAD)
export RAUC JOBS SOURCE_DATE_EPOCH OUT="$RUNNER_TEMP/build"
unset KEYS POLICY BUILD_DIR FACTORY_RECORD LOADER_VERSION SDFLASH_LEGACY_PREFIX
bash scripts/build-ab.sh
bash scripts/release-files.sh "$OUT/build" dist
