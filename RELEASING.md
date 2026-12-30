# Core62L release procedure

GitHub Actions builds every release from source. Only the release owner can create tags and start these workflows.

## Steps

1. Merge the changes into `master` through a pull request and wait for all checks to pass.
2. Optional: run **Actions → Release image → Run workflow** with the new version. This builds and checks a candidate without creating a release.
3. Create an annotated tag on the approved `master` commit:

   ```bash
   git fetch origin master --tags
   git tag -a V1.0.1 origin/master -m "V1.0.1"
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

## A/B checks for OP-TEE and reset support

- The release workflow invokes [ci-build-release.sh](scripts/ci-build-release.sh),
  which clears `LOADER_VERSION` and runs [build-ab.sh](scripts/build-ab.sh).
  Check that both A/B build scripts default to `1.0.14` and the OTA bundle
  carries that version. For upgrades with the same signing key the loader
  version must increase to install a changed BL32. Ordinary component CI
  runs the standalone SD build.
- Review the Debian LFS archive, its digest, package list and enabled units.
  Include the [provider manifest, patch and notices](filesystem/pkcs11-provider)
  and the matching ARM64 overlay binary. Keep generated certificates, test
  identities, private keys and device data out of the checkout and release.
- Run `python3 -IB tests/test_tee_key.py`, `python3 -IB tests/test_factory_reset.py`
  and `python3 -IB scripts/test-ab.py`. The image build checks the embedded
  application, provider digest and signed initramfs against the checkout.
- On a test device running the exact candidate, check `tee-key status` and
  [mutual TLS](README.md#95-device-keys-and-certificates-in-op-tee). Verify
  a test key and certificate pair before storing the certificate. Read the
  certificate back by URI and check that the server requires client credentials.
- Check `sudo somctl factory-reset --help` without requesting a reset. Record
  a real reset separately only if authorized and performed. Help output
  alone does not verify formatting or persistence.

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
