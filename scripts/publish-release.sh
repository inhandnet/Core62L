#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Upload the files of a tag build to a draft, compare them, then publish.
set -euo pipefail
version=${1:?}
[[ ${GITHUB_EVENT_NAME:-} == push && ${GITHUB_REF:-} == "refs/tags/$version" ]] || exit 1
[[ ${GITHUB_ACTOR_ID:-} == 49704703 && ${GH_REPO:-} == inhandnet/Core62L ]] || exit 1
(cd dist && sha256sum --check SHA256SUMS)
if state=$(gh release view "$version" --json isDraft --jq .isDraft 2>/dev/null); then
    [[ $state == true ]] || { echo 'This version is already public.' >&2; exit 1; }
else
    gh release create "$version" --verify-tag --draft --title "Core62L SDK $version" \
        --notes-file dist/release-body.md
fi
mapfile -t names < <(cut -c67- dist/SHA256SUMS)
(cd dist && gh release upload "$version" --clobber "${names[@]}" SHA256SUMS)
id=$(gh release view "$version" --json databaseId --jq .databaseId)
gh api "repos/$GH_REPO/releases/$id" > "$RUNNER_TEMP/draft.json"
python3 -B scripts/release.py remote --folder dist --release "$RUNNER_TEMP/draft.json"
gh release edit "$version" --draft=false --latest
gh release view "$version" --json url --jq .url
