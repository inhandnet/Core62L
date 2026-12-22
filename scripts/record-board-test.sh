#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Add the board test result to a public release. The images stay unchanged.
set -euo pipefail
version=${1:?}
[[ $version =~ ^V(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || exit 2
[[ ${GITHUB_EVENT_NAME:-} == workflow_dispatch && ${GITHUB_REF:-} == refs/heads/master ]] || exit 1
[[ ${GITHUB_ACTOR_ID:-} == 49704703 && ${GH_REPO:-} == inhandnet/Core62L ]] || exit 1
[[ $(gh release view "$version" --json isDraft --jq .isDraft) == false ]] ||
    { echo 'Publish the release first.' >&2; exit 1; }
work=$(mktemp -d)
gh release download "$version" --dir "$work" --pattern release.json --pattern SHA256SUMS
python3 -B scripts/release.py finalize --version "$version" --folder "$work"
gh release upload "$version" --clobber "$work"/{release.json,validation.json,SHA256SUMS}
# A rerun replaces the earlier board test section.
gh release view "$version" --json body --jq .body | sed '/^## Board test$/,$d' > "$work/body.md"
cat "$work/validation.md" >> "$work/body.md"
id=$(gh release view "$version" --json databaseId --jq .databaseId)
gh api "repos/$GH_REPO/releases/$id" > "$work/release-state.json"
python3 -B - "$work" <<'PY'
import sys
from pathlib import Path
sys.path.insert(0, "scripts")
import release
work = Path(sys.argv[1])
release.remote(work, work / "release-state.json", draft=False)
PY
gh release edit "$version" --notes-file "$work/body.md"
gh release view "$version" --json url --jq .url
