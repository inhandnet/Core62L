# Contributing to Core62L

Open a pull request against master. Keep a linear history and rebase your
changes before review. Use a separate commit for each logical change.
Review public diffs, commit messages and metadata for licensing, credentials,
internal references and personal or device identifiers.

## Commit format

Use an English subject with a lowercase first letter after the colon and
space. Use up to 72 printable ASCII characters, without a final period.
PR titles follow the same rule. Scope is optional. Add an exclamation mark
before the colon for a breaking change and explain the migration in the PR.

Allowed types are feat, fix, docs, perf, refactor, test, build, ci, chore,
revert and sync. See [.github/commit-policy.yml](.github/commit-policy.yml).

A single subject such as `fix(image): preserve file ownership` is enough.
Leave a blank line before an optional body. Wrap prose near 72 characters.
Omit co-author trailers. Both changelogs use localized headings and keep the
English change text from the subject. Body details stay in Git history.

For an explicitly supplied YAML `Message` block, include exactly one mapping
with `en` and `zh` strings of 1 to 500 characters each. The two summaries
then replace the subject text in their respective changelogs. This optional
format is checked strictly. No automatic translation service is used.

## Local validation

Use Python 3.12, PyYAML, Bash, GnuPG and sfdisk. On Ubuntu 24.04 the
additional packages are python3-yaml, gnupg and fdisk. Signature tests
use a temporary test key and synthetic fixtures.
In a trusted checkout you can opt in to the local hook and template.

~~~sh
git config --local core.hooksPath .githooks
git config --local commit.template .github/commit-template.txt
~~~

Run the checks from the repository root. Supply full commit IDs for the
base and head of a nonempty range. Start the first PR from the existing master
license commit. Later PRs must be rebased on the current master. The checks
validate exactly the new commits and exclude the base.

~~~sh
python3 -B -m unittest discover -s tests -v
python3 -B scripts/commit_policy.py --title "fix(image): preserve file ownership"
python3 -B scripts/commit_policy.py --file path/to/message.txt
python3 -B scripts/commit_policy.py --range "$BASE_SHA" "$HEAD_SHA"
~~~

## Scope

The commit-message job checks policy tests, the PR title on PR events and
each commit in the submitted range. The repository must have a previous
master commit for push checks. This workflow has read-only repository
permissions. Firmware builds, image verification, hardware validation,
license review, signatures and releases require separate evidence.

## Changelog preview

Use Python 3.12 and a full clone including tags. Generate an unpublished
preview with `python3 -B scripts/changelog.py --preview --ref HEAD --output out/notes`.
The output directory must be new. CI uses the actual pull request head for
the changelog and tests the proposed merge for compilation.
