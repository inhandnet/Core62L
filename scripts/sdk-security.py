#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Manage external SDK trust directories. No board access or production defaults."""
import argparse
import hashlib
from pathlib import Path
import os, subprocess as sp, re, tomllib, shutil, tempfile
ROOT = Path(__file__).resolve().parents[1]
PAIRS = ("boot/custMpk", "fit/core62l", "ota/signer")
def need(value, message):
    if not value:
        raise ValueError(message)

def ssl(*args):
    return sp.check_output(["openssl", *args], stdin=sp.DEVNULL, stderr=sp.DEVNULL)

def put(p, s):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(s)

def disposable(d):
    d.mkdir(parents=True, mode=0o700)
    (d/"TEST-ONLY").touch()
    for name in PAIRS:
        p = d/name
        p.parent.mkdir(mode=0o700)
        ssl("req", "-new", "-x509", "-newkey", "rsa:4096", "-nodes", "-days", "30",
            "-keyout", p.with_suffix(".key"), "-out", p.with_suffix(".crt"),
            "-subj", "/CN=Core62L offline test "+p.name,
            "-addext", "basicConstraints=critical,CA:TRUE")
    shutil.copyfile(d/"ota/signer.crt", d/"ota/keyring.pem")
    (d/"optee").mkdir(mode=0o700)
    # No TA signing key is needed by the OS build.
    ssl("genpkey","-algorithm","RSA","-pkeyopt","rsa_keygen_bits:3072","-out",d/"optee/ta.key")
    ssl("pkey","-in",d/"optee/ta.key","-pubout","-out",d/"optee/ta-public.pem")

def cert_only(f):
    data=f.read_bytes()
    need(re.fullmatch(rb"(?:\s*-----BEGIN CERTIFICATE-----[\r\nA-Za-z0-9+/=]+-----END CERTIFICATE-----\s*)+",data), "expected public certificate(s) only")

def verify(d):
    seen=set()
    for name in PAIRS:
        p = d/name
        k, c = p.with_suffix(".key"), p.with_suffix(".crt")
        need(k.is_file() and not k.stat().st_mode & 0o077 and not k.resolve().is_relative_to(ROOT),
             name+" private key must be external and mode 0600 or 0400")
        cert_only(c)
        pub=ssl("pkey","-in",k,"-passin","pass:","-pubout")
        need(ssl("x509","-in",c,"-pubkey","-noout")==pub, name+" certificate mismatch")
        ssl("x509","-in",c,"-noout","-checkend","0")
        if name.startswith(("boot/","fit/")):
            info=sp.check_output(
                ["openssl","rsa","-pubin","-text","-noout"],input=pub,stderr=sp.DEVNULL)
            need(b"4096 bit" in info and b"65537 " in info, "TI and FIT require RSA-4096 with exponent 65537")
        need(pub not in seen, "use a distinct key for each trust domain")
        seen.add(pub)
    ta=d/"optee/ta-public.pem"
    pub=ssl("rsa","-pubin","-in",ta,"-pubout")
    need(ta.read_bytes()==pub and pub not in seen, "expected a distinct OP-TEE TA public key in PEM format")
    info=ssl("rsa","-pubin","-in",ta,"-text","-noout")
    need(re.search(rb"\((?:3072|4096) bit\)",info) and b"65537 " in info, "TA public key requires RSA-3072 or RSA-4096 with exponent 65537")
    cert_only(d/"ota/keyring.pem")
    ssl("verify","-purpose","any","-CAfile",d/"ota/keyring.pem",d/"ota/signer.crt")

def policy(d,conf,out):
    s=tomllib.loads(conf.read_text())
    need(set(s)=={"ota","audit","provision","account","ssh"}, "policy sections")
    for k,fields in {"ota":{"rollback","minimum"},"audit":{"access"},"provision":{"enabled"},
                     "ssh":{"password_login"},"account":{"min_length","min_classes","max_failures","unlock_seconds"}}.items():
        need(set(s[k])==fields, "unexpected policy entry in "+k)
    r=s["ota"]["rollback"]
    m=s["ota"]["minimum"]
    need(r in ("none","current","minimum") and re.fullmatch(r"V\d+\.\d+\.\d+(?:-[A-Za-z0-9.]+)?",m), "invalid rollback configuration")
    for k,v in (("audit","access"),("provision","enabled"),("ssh","password_login")):
        need(type(s[k][v]) is bool, "policy boolean expected")
    a=s["account"]
    for field,lo,hi in (("min_length",12,128),("min_classes",3,4),("max_failures",1,100),("unlock_seconds",1,86400)):
        need(type(a[field]) is int and lo<=a[field]<=hi, "invalid "+field)
    allow=s["provision"]["enabled"]
    need(not allow or (not (d/"TEST-ONLY").exists() and b"Core62L offline test" not in ssl("x509","-in",d/"boot/custMpk.crt","-noout","-subject")),"test profiles cannot provision")
    record=os.environ.get("FACTORY_RECORD")
    digest=""
    if record:
        f=Path(record).resolve()
        need(allow and f.is_file() and not f.is_relative_to(ROOT) and 0<f.stat().st_size<=12288,
             "expected a small external factory record and enabled provisioning")
        digest=hashlib.sha256(f.read_bytes()).hexdigest()
    out.mkdir(parents=True,exist_ok=False)
    e=out/"etc"
    put(e/"som/ota.conf",f"OTA_COMPATIBLE=Core62L\nOTA_ROLLBACK={r}\nOTA_MIN_VERSION={m}\nPROVISION={int(allow)}\nFACTORY_SHA256={digest}\n")
    fit=ssl("x509","-in",d/"fit/core62l.crt","-noout","-pubkey")
    put(e/"som/fit.sha256",hashlib.sha256(fit).hexdigest()+"\n")
    put(e/"som/audit.conf", "AUDIT_ACCESS="+("yes" if s["audit"]["access"] else "no")+"\n")
    put(e/"rauc/keyring.pem",(d/"ota/keyring.pem").read_text())
    for file in ("pam.d/common-auth","pam.d/common-password","security/faillock.conf","ssh/sshd_config.d/00-core62l.conf"):
        v=(ROOT/"rootfs/enroll/etc"/file).read_text()
        for k,k2 in (("minlen","min_length"),("minclass","min_classes"),("deny","max_failures"),("unlock_time","unlock_seconds")):
            v=re.sub(r"\b"+k+r"\s*=\s*\d+",k+"="+str(a[k2]),v)
        if file.startswith("ssh/"):
            v=re.sub(r"(?im)^(PasswordAuthentication|KbdInteractiveAuthentication)\s+.*\n?", "", v)
            v=("PasswordAuthentication "+("yes" if s["ssh"]["password_login"] else "no")+"\nKbdInteractiveAuthentication no\n"+v)
        put(e/file,v)
    put(e/"core62l-security.toml",conf.read_text())
    print("PASS policy and public trust prepared, provisioning="+str(allow))

def export_trust(d, dest):
    """Prepare public GPG verification files only. The signing machine stays separate."""
    fingerprint=(d/"release/signer.txt").read_text(encoding="ascii").strip()
    need(re.fullmatch("[A-F0-9]{40}",fingerprint), "expected full OpenPGP signing fingerprint")
    ring=d/"release/core62l.gpg"
    with tempfile.TemporaryDirectory() as home:
        args=["gpg","--homedir",home,"--no-options","--batch","--no-tty","--no-auto-key-retrieve"]
        packets=sp.check_output(args+["--list-packets",ring],stderr=sp.DEVNULL)
        need(b":secret" not in packets, "public release key only")
        info=sp.check_output(args+["--with-colons","--show-keys",ring],stderr=sp.DEVNULL,text=True)
        pubs=[x for x in info.splitlines() if x.startswith("pub:")]
        records=[x.split(":") for x in info.splitlines()]
        need(len(pubs)==1 and any(i and row[0]=="fpr" and row[9]==fingerprint and
             records[i-1][0] in ("pub","sub") and records[i-1][1] not in ("e","r","d") and
             "s" in records[i-1][11] for i,row in enumerate(records)), "wrong or inactive signing key")
    dest.mkdir(parents=True,exist_ok=False)
    put(dest/"signer.txt", fingerprint+"\n")
    shutil.copyfile(ring,dest/"core62l.gpg")
    print("PASS public release trust staged for review")

def main():
    os.umask(0o077)
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("action", choices=("init-test","check","render","export-release-trust"))
    ap.add_argument("--keys", required=True, type=Path)
    ap.add_argument("--policy", type=Path, default=ROOT/"configs/security.toml")
    ap.add_argument("--output",type=Path)
    a=ap.parse_args()
    d=a.keys.resolve()
    need(not d.is_relative_to(ROOT), "keys must stay outside the source tree")
    if a.action=="export-release-trust":
        need(a.output is not None, "--output is required")
        export_trust(d,a.output)
        return
    if a.action=="init-test":
        disposable(d)
    verify(d)
    if a.action=="render":
        need(a.output is not None, "--output is required")
        policy(d,a.policy,a.output)
    print("PASS external boot, FIT, OP-TEE, OTA credentials and OTA keyring")
if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError,sp.CalledProcessError,KeyError,TypeError) as ex:
        raise SystemExit("FAIL "+("OpenSSL validation failed" if isinstance(ex,sp.CalledProcessError) else str(ex)))
