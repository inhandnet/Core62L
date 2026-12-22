#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Manage external SDK trust directories. No board access or production defaults."""
import argparse
import hashlib
from pathlib import Path
import os, subprocess as sp, re, tomllib, shutil, tempfile
ROOT = Path(__file__).resolve().parents[1]
TI_CRT_SHA256 = "a8ae29d0845832350be3695db6df5bbfe54cae36aff543a09ddefcd97f701a67"
TI_SPKI_SHA256 = "00acfeb4d70d02eeabb36d01690d2b450f471ad40f7fde5f8247673567ddc0b0"


def ti_profile(d):
    return (d/"TI-DEVELOPMENT").is_file()


def fit_name(d):
    return "custMpk" if ti_profile(d) else "core62l"


def signing_pairs(d):
    return ("boot/custMpk", "fit/"+fit_name(d), "ota/signer")


def ti_public(pub):
    der = sp.check_output(["openssl","pkey","-pubin","-outform","DER"], input=pub, stderr=sp.DEVNULL)
    return hashlib.sha256(der).hexdigest() == TI_SPKI_SHA256


def init_ti(d, ta_public):
    """Stage only the pinned upstream fixtures, never provisioning or release material."""
    d.mkdir(parents=True, mode=0o700)
    (d/"TEST-ONLY").touch()
    (d/"TI-DEVELOPMENT").touch()
    with tempfile.TemporaryDirectory(dir=d) as work:
        fixtures = Path(work)/"fixtures"
        sp.run(["bash", ROOT/"scripts/prepare-dev-inputs.sh", fixtures], check=True)
        for name in signing_pairs(d):
            p = d/name
            p.parent.mkdir(mode=0o700)
            for suffix in (".key", ".crt"):
                shutil.copyfile(fixtures/("custMpk"+suffix), p.with_suffix(suffix))
        shutil.copyfile(fixtures/"custMpk.crt", d/"ota/keyring.pem")
    if ta_public:
        # Preserve an existing, independent TA public key when repacking BL32.
        pub = ssl("rsa","-pubin","-in",ta_public,"-pubout")
        need(ta_public.read_bytes()==pub, "expected only a public TA key")
        (d/"optee").mkdir(mode=0o700)
        (d/"optee/ta-public.pem").write_bytes(pub)
    else:
        generate_ta(d)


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
    for name in signing_pairs(d):
        p = d/name
        p.parent.mkdir(mode=0o700)
        ssl("req", "-new", "-x509", "-newkey", "rsa:4096", "-nodes", "-days", "30",
            "-keyout", p.with_suffix(".key"), "-out", p.with_suffix(".crt"),
            "-subj", "/CN=Core62L offline test "+p.name,
            "-addext", "basicConstraints=critical,CA:TRUE")
    shutil.copyfile(d/"ota/signer.crt", d/"ota/keyring.pem")
    generate_ta(d)


def generate_ta(d):
    (d/"optee").mkdir(mode=0o700)
    # No TA signing key is needed by the OS build.
    ssl("genpkey","-algorithm","RSA","-pkeyopt","rsa_keygen_bits:3072","-out",d/"optee/ta.key")
    ssl("pkey","-in",d/"optee/ta.key","-pubout","-out",d/"optee/ta-public.pem")

def cert_only(f):
    data=f.read_bytes()
    need(re.fullmatch(rb"(?:\s*-----BEGIN CERTIFICATE-----[\r\nA-Za-z0-9+/=]+-----END CERTIFICATE-----\s*)+",data), "expected public certificate(s) only")

def verify(d):
    ti = ti_profile(d)
    if ti:
        need((d/"TEST-ONLY").is_file(), "TI development profile requires TEST-ONLY")
        need(not os.environ.get("FACTORY_RECORD"), "factory data forbidden with TI development keys")
        if "VER" in os.environ:
            need(re.fullmatch(r"V[0-9]+\.[0-9]+\.[0-9]+(-dev[0-9]+)?", os.environ["VER"]),
                 "TI development keys require Vx.y.z or Vx.y.z-devN")
    seen=set()
    for name in signing_pairs(d):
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
        if ti:
            need(ti_public(pub) and hashlib.sha256(c.read_bytes()).hexdigest()==TI_CRT_SHA256,
                 "only the pinned TI certificate is valid in the TI development profile")
        else:
            need(not ti_public(pub), "public TI key outside the TI development profile")
            need(pub not in seen, "use a distinct key for each trust domain")
        seen.add(pub)
    ta=d/"optee/ta-public.pem"
    pub=ssl("rsa","-pubin","-in",ta,"-pubout")
    need(ta.read_bytes()==pub and pub not in seen and not ti_public(pub), "expected a distinct OP-TEE TA public key in PEM format")
    info=ssl("rsa","-pubin","-in",ta,"-text","-noout")
    need(re.search(rb"\((?:3072|4096) bit\)",info) and b"65537 " in info, "TA public key requires RSA-3072 or RSA-4096 with exponent 65537")
    ring = d/"ota/keyring.pem"
    cert_only(ring)
    if ti:
        need(hashlib.sha256(ring.read_bytes()).hexdigest()==TI_CRT_SHA256,
             "TI development keyring must match the pinned certificate")
    else:
        # A custom CA bundle must never include the publicly known TI key.
        for pem in re.findall(rb"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----",ring.read_bytes(),re.S):
            key = sp.check_output(["openssl","x509","-pubkey","-noout"],input=pem,stderr=sp.DEVNULL)
            need(not ti_public(key), "public TI key in custom OTA trust")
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
    need(not (allow and ti_profile(d)), "TI development credentials cannot provision")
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
    fit=ssl("x509","-in",d/"fit"/(fit_name(d)+".crt"),"-noout","-pubkey")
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
    ap.add_argument("action", choices=("init-dev","init-test","check","fit-name","render","export-release-trust"))
    ap.add_argument("--keys", required=True, type=Path)
    ap.add_argument("--policy", type=Path, default=ROOT/"configs/security.toml")
    ap.add_argument("--output",type=Path)
    ap.add_argument("--ta-public",type=Path,help="reuse the TA public PEM when creating a TI development profile")
    a=ap.parse_args()
    need(a.action=="init-dev" or a.ta_public is None, "--ta-public requires init-dev")
    d=a.keys.resolve()
    need(not d.is_relative_to(ROOT), "keys must stay outside the source tree")
    if a.action=="init-dev":
        init_ti(d,a.ta_public)
    if a.action=="export-release-trust":
        need(not ti_profile(d), "release credentials must be separate from TI development")
        need(a.output is not None, "--output is required")
        export_trust(d,a.output)
        return
    if a.action=="init-test":
        disposable(d)
    verify(d)
    if a.action=="fit-name":
        print(fit_name(d))
        return
    if ti_profile(d):
        print("TI custMpk public key, SDK default. No production or provisioning use.")
    if a.action=="render":
        need(a.output is not None, "--output is required")
        policy(d,a.policy,a.output)
    print("PASS external boot, FIT, OP-TEE, OTA credentials and OTA keyring")
if __name__=="__main__":
    try:
        main()
    except (ValueError,OSError,sp.CalledProcessError,KeyError,TypeError) as ex:
        raise SystemExit("FAIL "+("credential command failed" if isinstance(ex,sp.CalledProcessError) else str(ex)))
