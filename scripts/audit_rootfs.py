# SPDX-License-Identifier: Apache-2.0
"""Audit the Debian application archive before applying any board files."""
from pathlib import PurePosixPath
import re

RING = "/usr/share/keyrings/debian-archive-keyring.gpg"
SUITES = (("debian", "trixie"), ("debian", "trixie-updates"), ("debian-security", "trixie-security"))
LIVE = "".join(f"deb [arch=arm64 signed-by={RING}] https://deb.debian.org/{repo} {suite} main\n" for repo, suite in SUITES)
STATUS = "var/lib/dpkg/status"
APT = "etc/apt/sources.list"
FIXED = {APT: LIVE, "etc/machine-id": "", "etc/hostname": "core62l\n", "etc/resolv.conf": ""}
NEEDED = {"base-files", "apt", "dpkg", "passwd", "ca-certificates", "debian-archive-keyring"}
FORBID = {"rauc", "libubootenv-tool", "squashfs-tools", "dmsetup"}
def require(test, label):
    if not test:
        raise ValueError(label)

def packages(status):
    found = {}
    for para in re.split(r"\n\n+", status.strip()):
        fields = {}
        for line in para.splitlines():
            if line.startswith((" ", "\t")):
                continue
            key, sep, value = line.partition(":")
            require(re.fullmatch(r"[A-Za-z0-9-]+",key) and (not value or value.startswith((" ", "\t"))), "malformed field")
            value = value.lstrip(" \t")
            require(sep and key not in fields, "malformed package metadata")
            fields[key] = value
        name, ver, arch = [fields.get(k, "") for k in ["Package", "Version", "Architecture"]]
        require(fields.get("Status") == "install ok installed", "package status")
        require(arch in ("arm64", "all") and name not in found and name not in FORBID, "package scope")
        require(re.fullmatch(r"[a-z0-9][a-z0-9+.-]+", name) and re.fullmatch(r"[0-9][\w.+:~-]*", ver), "package identity")
        source = re.fullmatch(r"([a-z0-9][a-z0-9+.-]+)(?: \(([0-9][\w.+:~-]*)\))?", fields.get("Source", name))
        require(source, "source package identity")
        found[name] = (name, ver, arch, source[1], source[2] or ver)
    require(NEEDED <= found.keys() and found["dpkg"][2] == "arm64" and found["base-files"][1].startswith("13"), "Debian 13 base")
    return "package\tversion\tarchitecture\tsource\tsource_version\n" + "".join("\t".join(found[k]) + "\n" for k in sorted(found))

def records(data, count):
    result = {}
    for line in data.splitlines():
        parts = line.split(":")
        require(len(parts) == count and parts[0] and parts[0] not in result, "account record")
        result[parts[0]] = parts[1:]
    require("root" in result, "root record")
    return result

def audit(archive):
    needed = set(FIXED) | {STATUS, "etc/passwd", "etc/shadow", "etc/gshadow"}
    data, seen, dirs = {}, set(), set()
    for f in archive:
        path = PurePosixPath(f.name)
        name = str(path)
        require(not path.is_absolute() and ".." not in path.parts and name not in seen, "unsafe archive name")
        seen.add(name)
        if f.isdir():
            dirs.add(name)
        require(all(0 <= i < 1000 or i == 65534 for i in (f.uid, f.gid)), "archive owner")
        require(not (name.startswith(("home/", "etc/apt/sources.list.d/", "root/.ssh/", "etc/apt/auth.conf.d/"))
                     or ".ssh" in path.parts or ".gnupg" in path.parts
                     or path.name.startswith(("ssh_host_", "id_rsa", "id_ed25519", "id_ecdsa", "id_dsa"))
                     or path.name in {"authorized_keys", "authorized_keys2", "known_hosts", ".bash_history", ".netrc"}
                     or name in {"var/lib/dbus/machine-id", "var/lib/systemd/random-seed", "etc/shadow-", "etc/gshadow-", "etc/apt/auth.conf"}), "forbidden state")
        if name in needed:
            require(f.isfile() and not f.mode & 0o022 and f.uid == 0 and f.size <= 32*1024*1024, "metadata type")
            if name in ("etc/shadow", "etc/gshadow"):
                require(not f.mode & 0o037 and f.gid in (0,42), "shadow permissions")
            data[name] = archive.extractfile(f).read().decode("utf-8")
    require(needed == data.keys(), "missing metadata")
    for name in needed:
        require(all(str(p) not in seen or str(p) in dirs for p in PurePosixPath(name).parents), "metadata parent link")
    require(all(data[k] == v for k,v in FIXED.items()), "unsealed base")
    users = records(data["etc/passwd"], 7)
    shadow = records(data["etc/shadow"], 9)
    groups = records(data["etc/gshadow"], 4)
    require(shadow.keys() == users.keys(), "shadow coverage")
    for name, (password, uid, gid, _, home, shell) in users.items():
        require(password == "x" and uid.isdecimal() and gid.isdecimal() and not home.startswith("/home/"), "account policy")
        require((name == "root" and uid == gid == "0") or
                (name != "root" and (1 <= int(uid) < 1000 or int(uid) == 65534)
                 and shell in ("/bin/false", "/usr/sbin/nologin", "/bin/sync")), "interactive user")
        require(shadow[name][0] in ("!", "!!", "*", "!*"), "user credential")
    require(all(x[0] in ("!", "!!", "*", "!*") for x in groups.values()), "group credential")
    for path in ("var/cache/cracklib/cracklib_dict.pwd", "var/cache/cracklib/cracklib_dict.pwi",
                 "var/cache/cracklib/cracklib_dict.hwm", "usr/sbin/sfdisk", "usr/sbin/resize2fs",
                 "usr/sbin/sshd", "usr/lib/systemd/systemd-networkd"):
        require(path in seen, "missing runtime file " + path)
    return packages(data[STATUS])
