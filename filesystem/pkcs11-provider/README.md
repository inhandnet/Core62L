# OpenSSL provider for the A/B image

The overlay includes the ARM64 module `pkcs11-tee.so`. Its base is Debian 13
[pkcs11-provider 1.0-3](https://sources.debian.org/src/pkcs11-provider/1.0-3/).
The [patch](keep-public-keys-out.patch) keeps external keys such as server
public keys in OpenSSL. Otherwise repeated TLS connections in a long-lived
process can fill the PKCS#11 token's memory. The stock Debian module remains
installed separately. See [copyright](copyright) and [licensing](../../THIRD-PARTY-NOTICES.md).

Run from the BSP root as a regular user to verify the checked-in binary.

```bash
(cd filesystem/overlay && sha256sum -c ../pkcs11-provider/SHA256SUMS)
```

A normal image build performs this check offline. To review a provider change,
use a Linux development host with Docker and a Debian mirror that still carries
the source version above. The optional build downloads its dependencies.
Write to a new directory so the existing module stays intact.

```bash
work=$(mktemp -d)
bash filesystem/pkcs11-provider/build.sh "$work/pkcs11-tee.so"
```

Toolchain and mirror changes can affect the digest. For a reviewed replacement,
update the binary, [SHA256SUMS](SHA256SUMS), source references, patch and notices
together. Check loading, signing, certificate retrieval and repeated TLS
connections on the target. The package inventory reports the stock Debian
package. The manifest in this directory identifies the additional overlay module.
