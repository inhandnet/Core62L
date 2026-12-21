#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
# Offline only. Supply a pre-reviewed package and an independent build receipt.
set -euo pipefail
[[ $# == 2 && -z ${CI:-} && -z ${GITHUB_ACTIONS:-} ]] ||
    { echo 'Usage on the offline signer: sign-release.sh ASSETS INPUTS' >&2; exit 2; }
assets=$(realpath -e "$1")
inputs=$(realpath -e "$2")
cd "$(dirname "$0")/.."
[[ -f release/signer.txt && -s release/core62l.gpg ]] ||
    { echo 'Missing reviewed public trust anchor' >&2; exit 2; }
fingerprint=$(<release/signer.txt)
[[ $fingerprint =~ ^[A-F0-9]{40}$ ]]
python3 -B scripts/check_release.py "$assets" "$inputs"
[[ ! -e $assets/SHA256SUMS.sig && ! -L $assets/SHA256SUMS.sig ]]
gpg --no-options --batch --local-user "$fingerprint!" --digest-algo SHA256 \
    --detach-sign --output "$assets/SHA256SUMS.sig" "$assets/SHA256SUMS"
python3 -B - "$assets" <<'PY'
from pathlib import Path
import sys
from scripts.release_gate import verify_signature, TRUST
verify_signature(Path(sys.argv[1]), TRUST)
PY
sha256sum "$assets/SHA256SUMS"
