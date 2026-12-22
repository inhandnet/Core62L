# Core62L release procedure

GitHub Actions builds every release from source. Only the release owner can create tags and start these workflows.

## Steps

1. Merge the changes into `master` through a pull request and wait for all checks to pass.
2. Optional: run **Actions → Release image → Run workflow** with the new version. This builds and checks a candidate without creating a release.
3. Create an annotated tag on the approved `master` commit:

   ```bash
   git fetch origin master --tags
   git tag -a V1.0.1 origin/master -m "Core62L SDK V1.0.1"
   git push origin V1.0.1
   ```

4. The tag starts **Release image**. It compiles the SDK, checks the images, generates both changelogs, uploads everything to a draft and compares the checksums. It then publishes the release automatically.
5. Download the SDFLASH image from the release, compare it with `SHA256SUMS` and test it on a board.
6. Run **Actions → Record board test** from `master`. Enter the version, the SHA-256 of the tested SDFLASH file, the tests that passed and the functions not tested. The workflow adds `validation.json` and updates `release.json`, `SHA256SUMS` and the release notes.

## Rules

- A new release shows `hardwareBootTest: false` until its own image passes a board test. Another build has a different digest and needs a new test.
- The images of a public release are never replaced. Fix problems in a new version.
- Published tags cannot be moved or deleted.
- If a job fails, rerun it. The tag stays in place. A code change needs a new tag.
- Do not enter serial numbers, addresses or tester names in the workflow inputs.

## Release files

| File | Content |
| --- | --- |
| `Core62L-SDFLASH-*.img.xz` | SD card installer |
| `Core62L-BURN-*.img.xz` | eMMC user area image |
| `Core62L-*.raucb` | Signed A/B update |
| `Core62L-*-packages.tsv` | Debian packages and source versions |
| `CHANGELOG.en.md`, `CHANGELOG.zh.md` | Changelogs generated from the commit messages |
| `release.json` | Metadata used by the developer website |
| `validation.json` | Board test result, added after testing |
| `SHA256SUMS` | Checksums of all files above |

The images use the public TI `custMpk` development key. Products need their own keys, as described in the [README](README.md#92-signing-keys).
