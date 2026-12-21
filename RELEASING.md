# Core62L release procedure

No firmware has been qualified by these scripts alone. The manual CI image check verifies a development build only.
Do not rename an untested build into a release. An approved candidate, source
availability, a controlled board test and an approved offline signer are
prerequisites for a release.

## Roles and inputs

- Keep the signing key offline. Independently verify and review the public
  keyring in `release/core62l.gpg` and the exact uppercase 40-digit signing
  fingerprint in `release/signer.txt`. Both files are intentionally absent
  until a product key is approved. Never reuse a platform test key.
- Keep the branch linear. Use an annotated stable tag of the form Vx.y.z
  pointing directly to an approved commit on master. The tag job checks
  provenance and renders both changelogs. Version tags are public. Obtain
  approval before creating one. Reserve separate build-input tags for pinned
  dependencies. The build inputs need an independently reviewed lock.
- Before creating a draft, review source licensing, the complete corresponding
  source and build instructions, third-party notices, the Debian package
  snapshot and source offer. Inspect image partitions and contents for
  private material. Keep private records outside the checkout and CI.

## Validate the exact image

1. Use an approved, clean image build. Record the commit, version, board
   revision, SoC, memory, kernel, input hashes, image layout and SHA-256 of
   the final compressed bytes. In an authorized draft for the existing tag,
   set the target to the full commit ID. Attach the reviewed image only.
   A draft does not hide the tag or source history. Keep its numeric ID.
2. Download that draft asset, check the digest against the independent
   build receipt, then obtain hardware authorization. Record boot and
   interface tests on the intended revision. Retain raw evidence privately.
   A changed image needs a new test. Do not rebuild the image after testing.
3. Use an independent `inputs/expected.json` and original compiler and
   rootfs archives. The schema is illustrated by the synthetic fixture in
   tests/test_package_release.py. The receipt must contain a test plan,
   real results and the report and tested image digests. Also record
   packagesSha256 from the verified package inventory and sourceOfferSha256
   from the separately reviewed three-year source offer. Use the UTC Debian
   snapshot from the lock. The offer must identify how to obtain all
   corresponding source. Keep proof of availability and review separately.
   Generate the SPDX inventory using scripts/sbom.py with the intended
   --version and the verified build directory. Compare the compressed
   SHA-256 to the draft before and after copying. The inventory must bind
   those bytes, all five components, Debian versions and relationships. Record the exact
   board, kernel and commit. Each of `build`, `imageStructure` and
   `hardwareBootTest` must be a verified boolean true. The packaging and
   pre-signature checks reject missing or contradictory receipts. Under `payload/`
   supply only core62l-Vx.y.z.img.xz, core62l-Vx.y.z.spdx.json,
   validation.json, packages.tsv and SOURCE-OFFER.md. Allow only reviewed
   test names and results. No serial logs, tester details or network IDs.
4. In a trusted checkout containing the complete tag history, prepare the
   package in a new directory. Review its nine files and release-body.md.
   Only the authorized offline signer performs the last command.

```sh
python3 -B scripts/package_release.py --inputs inputs --payload payload --output dist
python3 -B scripts/check_release.py dist/assets inputs
bash scripts/sign-release.sh dist/assets inputs
```

5. Add only the other eight assets and SHA256SUMS.sig to the same draft.
   Never replace the image. The detached OpenPGP signature covers the entire
   SHA256SUMS file, including the image and its hardware report. Preserve
   the manifest digest through an independent review channel.
6. From master, the designated publisher can run the manual draft check
   with the numeric ID, version, independently tested image digest and
   approved manifest digest. The default check has read-only permissions.
   If GitHub prevents that token from seeing a draft, stop and review draft
   access. Never select publication just to obtain read access. Only after
   separate approval run a fresh dispatch with publication selected. The
   write-enabled job matches the dispatch inputs to the exact draft and
   digests. It checks the tag, exact ten assets, GitHub digests, signature,
   hardware result, source and notes. Both jobs recheck draft and refs before
   completion. Only the publication job can make the draft public. On a
   failed final request inspect the actual remote
   state before any retry. No workflow creates or replaces tags.

The public verification procedure uses a trusted release keyring obtained
independently. Compare the signing fingerprint, verify the detached signature
over SHA256SUMS and run `sha256sum -c SHA256SUMS` in the download directory.
Keep all ten assets together.
