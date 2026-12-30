# SPDX-License-Identifier: Apache-2.0
"""Offline checks for the device key tool, TLS examples and A/B overlay."""
import base64
from contextlib import redirect_stdout
from importlib.machinery import SourceFileLoader
from importlib.util import module_from_spec, spec_from_loader
import io
import os
from pathlib import Path
import re
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
OVERLAY = ROOT / "filesystem/overlay"
EXAMPLES = ROOT / "filesystem/tee-examples"
TOOL = OVERLAY / "usr/bin/tee-key"
LOADER = SourceFileLoader("tee_key", str(TOOL))
tool = module_from_spec(spec_from_loader(LOADER.name, LOADER))
LOADER.exec_module(tool)


class TeeKey(unittest.TestCase):
    def test_help(self):
        self.assertTrue(os.access(TOOL, os.X_OK))
        out = subprocess.check_output([TOOL], text=True)
        for cmd in ("status", "init", "import", "new", "list", "test", "cert",
                    "csr", "sign", "transport", "delete", "reset"):
            self.assertIn("tee-key " + cmd, out)

    def test_status_does_not_create_a_token(self):
        with patch.object(tool, "Token") as token, patch.object(tool, "chip_type", return_value="HS-FS"), \
                patch.object(tool.os.path, "ismount", return_value=True), \
                patch.object(tool.shutil, "disk_usage", return_value=(4096, 1024, 3072)), \
                patch.object(tool.subprocess, "run", return_value=SimpleNamespace(stdout="active", returncode=0)), \
                redirect_stdout(io.StringIO()) as out:
            token.return_value.login.return_value = None
            tool.command_status(None)
            token.return_value.login.assert_called_once_with(create=False)
            self.assertIn("Private keys: 0 (token not initialized)", out.getvalue())

    def test_private_uri_only_and_safe_reuse(self):
        reference = tool.reference("client-01").encode()
        contents = base64.b64decode(b"".join(reference.splitlines()[1:-1]), validate=True)
        self.assertTrue(contents.endswith(b"pkcs11:token=device;object=client-01;type=private"))
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "client.pem"
            self.assertTrue(tool.save_output(dest, reference))
            self.assertFalse(tool.save_output(dest, reference))
            with self.assertRaisesRegex(SystemExit, "different content"):
                tool.save_output(dest, b"different")
            self.assertEqual(dest.read_bytes(), reference)

    def test_unsupported_inputs_stop_before_token_access(self):
        unsupported = subprocess.check_output(["openssl", "genpkey", "-algorithm", "Ed25519"])
        with tempfile.TemporaryDirectory() as tmp, patch.object(tool, "Token") as token:
            args = SimpleNamespace(file=Path(tmp) / "in", name="example", out=Path(tmp) / "out")
            for raw, error in [(unsupported, "unsupported Ed25519"),
                               (b"-----BEGIN ENCRYPTED PRIVATE KEY-----\n", "has a password")]:
                args.file.write_bytes(raw)
                with self.assertRaisesRegex(SystemExit, error):
                    tool.command_import(args)
                token.assert_not_called()
                self.assertFalse(args.out.exists())

    def test_import_cleanup_on_failed_self_test(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(tool, "Token") as token, \
                patch.object(tool, "store"), patch.object(tool, "import_plain"), \
                patch.object(tool, "signs", return_value=False):
            args = SimpleNamespace(file=Path(tmp) / "in", name="example", out=Path(tmp) / "out")
            args.file.write_bytes(subprocess.check_output(
                ["openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256"]))
            session = token.return_value.login.return_value
            session.find.return_value = []
            with self.assertRaisesRegex(SystemExit, "nothing imported"):
                tool.command_import(args)
            session.remove.assert_called_once_with(args.name, (tool.CKA_ID, tool.key_id(args.name)))
            self.assertFalse(args.out.exists())

    def test_encrypted_import_envelope(self):
        # A disposable RSA transport key stands in for the target. Check the
        # example's output against the actual parser, without opening a token.
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)

            def run(*command, data=None):
                return subprocess.check_output(command, cwd=work, input=data, stderr=subprocess.PIPE)

            transport = run("openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:3072")
            run("openssl", "pkey", "-pubout", "-out", "transport.pem", data=transport)
            device = run("openssl", "genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256")
            (work / "device.key").write_bytes(device)
            run("bash", EXAMPLES / "tee-encrypt", "transport.pem", "device.key", "device.enc")
            envelope = (work / "device.enc").read_bytes()
            plain, public, wrapped = tool.decode_input(envelope)
            self.assertIsNone(plain)
            self.assertEqual(public, run("openssl", "pkey", "-pubout", data=device))
            self.assertGreater(len(wrapped), 3072 // 8 + 16)
            self.assertNotIn(b"PRIVATE KEY", envelope)
            self.assertNotIn(run("openssl", "pkcs8", "-topk8", "-nocrypt", "-outform", "DER", data=device), wrapped)

    def test_provider_and_storage(self):
        cfg = (OVERLAY / "etc/ssl/openssl-tee.cnf").read_text()
        self.assertIn("pkcs11-module-path = " + tool.MODULE, cfg)
        self.assertIn("pkcs11-module-encode-provider-uri-to-pem = true", cfg)
        provider = re.search(r"^module = /(.*)$", cfg, re.M)[1]
        manifest = OVERLAY.parent / "pkcs11-provider/SHA256SUMS"
        self.assertIn("  " + provider + "\n", manifest.read_text())
        subprocess.run(["sha256sum", "--check", "--quiet", manifest], cwd=OVERLAY, check=True)
        # ELF64 little-endian, EM_AARCH64.
        data = (OVERLAY / provider).read_bytes()
        self.assertEqual((data[:6], data[18:20]), (b"\x7fELF\x02\x01", b"\xb7\x00"))
        units = OVERLAY / "usr/lib/systemd/system"
        service = (units / "tee-supplicant.service.d/50-som.conf").read_text()
        self.assertIn("mountpoint -q /persist", service)
        self.assertIn("--fs-parent-path " + tool.STORAGE, service)
        self.assertIn("OPENSSL_CONF=" + tool.CONFIG, (units / "tee-proxy@.service").read_text())


class CertificateRenewal(unittest.TestCase):
    def test_renewal_checks_pair_before_replacement_and_compares_readback(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            real = os.environ["PATH"]
            env = dict(os.environ, PATH=f"{d}:{real}", ORIGINAL_PATH=real)
            # Keep openssl real except for the listener and the certificate URI.
            scripts = {"openssl": r'''
export PATH="$ORIGINAL_PATH"
if [[ $1 == s_server ]]; then exit 0; fi
if [[ $1 == x509 && $2 == -in && $3 == 'pkcs11:token=device;object=client-01;type=cert' ]]; then
    shift 3
    exec openssl x509 -in token.crt "$@"
fi
exec openssl "$@"
''', "tee-key": r'''
[[ $2 == client-01 ]]
case $1 in
    test) openssl x509 -in "$3" -pubkey -noout | cmp -s - public.pem ;;
    cert) cp "$3" token.crt ;;
    *) exit 2 ;;
esac
'''}
            for name, script in scripts.items():
                (d / name).write_text("#!/bin/bash\nset -eo pipefail\n" + script)
                (d / name).chmod(0o700)

            def invoke(*args, ok=True):
                result = subprocess.run(args, cwd=d, env=env, capture_output=True)
                self.assertEqual(result.returncode == 0, ok, result.stderr)
                return result.stdout

            invoke("bash", EXAMPLES / "test-server.sh", "127.0.0.1")
            old = (d / "certs/device.crt").read_bytes()
            for path in ("device.crt", "token.crt"):
                (d / path).write_bytes(old)
            (d / "public.pem").write_bytes(invoke("openssl", "pkey", "-in", "certs/device.key", "-pubout"))
            for key, matches in (("server", False), ("device", True)):
                invoke("openssl", "req", "-x509", "-key", f"certs/{key}.key", "-subj", "/CN=device-01",
                       "-CA", "certs/ca.crt", "-CAkey", "certs/ca.key", "-extensions", "usr_cert",
                       "-addext", "extendedKeyUsage=clientAuth", "-out", "new.crt")
                invoke("bash", EXAMPLES / "update-cert.sh", "client-01", "new.crt", "certs/ca.crt", "device.crt",
                       ok=matches)
                expected = (d / "new.crt").read_bytes() if matches else old
                self.assertEqual((d / "token.crt").read_bytes(), expected)
                self.assertEqual((d / "device.crt").read_bytes(), expected)
                self.assertEqual((d / "device.crt.bak").exists(), matches)
            self.assertEqual((d / "device.crt.bak").read_bytes(), old)


if __name__ == "__main__":
    unittest.main()
