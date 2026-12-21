#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Generate SPDX 2.3 from the verified raw image and the exact compressed file.

Adapted from InHand's Mo62A scripts/sbom.py. Include firmware, bind the
compressed bytes and validate the installed Debian source package inventory.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
import audit_rootfs
import check_image as image

REPO = "https://github.com/inhandnet/Core62L"
COMPONENTS = {"u-boot": "2026.01", "trusted-firmware-a": "2.15",
              "optee-os": "4.10.0", "ti-sysfw": "12.01.02"}


def digest(path):
    with image.regular(path) as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def package(name, version, ident):
    return {"SPDXID": "SPDXRef-" + ident, "name": name, "versionInfo": version,
            "downloadLocation": "NOASSERTION", "filesAnalyzed": False,
            "licenseConcluded": "NOASSERTION", "licenseDeclared": "NOASSERTION",
            "copyrightText": "NOASSERTION"}


def document(version, kernel, checksum, manifest, created):
    image.require(version == "development" or re.fullmatch(
        r"V(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", version), "invalid version")
    image.require(re.fullmatch("[a-f0-9]{64}", checksum), "invalid image hash")
    image.require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", created),
                  "invalid creation time")
    datetime.strptime(created, "%Y-%m-%dT%H:%M:%SZ")
    image.require(manifest.startswith("package\tversion\tarchitecture\tsource\tsource_version\n")
                  and manifest.endswith("\n") and "\r" not in manifest, "package list header")
    name = "core62l-" + version + ".img.xz"
    top = package(name, version, "Image")
    top["primaryPackagePurpose"] = "OPERATING-SYSTEM"
    top["checksums"] = [{"algorithm": "SHA256", "checksumValue": checksum}]
    entries = [top]
    for label, ver in {"linux": kernel, **COMPONENTS}.items():
        entries.append(package(label, ver, "Component-" + label))
    previous = ""
    for line in manifest.splitlines()[1:]:
        binary, ver, arch, source, source_ver = line.split("\t")
        image.require(binary > previous and arch in ("arm64", "all")
                      and all(re.fullmatch(r"[a-z0-9][a-z0-9+.-]+", n) for n in (binary, source))
                      and all(re.fullmatch(r"[0-9][A-Za-z0-9.+:~-]*", n) for n in (ver, source_ver)),
                      "package identity or order")
        previous = binary
        entry = package(binary, ver, "Debian-" + re.sub(r"[^a-z0-9.-]", "-", binary) + "-" + arch)
        entry["sourceInfo"] = f"Debian source package {source} ({source_ver})"
        entry["externalRefs"] = [{"referenceCategory":"PACKAGE-MANAGER","referenceType":"purl",
            "referenceLocator":f"pkg:deb/debian/{quote(binary,safe='')}@{quote(ver,safe='')}?arch={arch}"}]
        entries.append(entry)
    image.require(len(entries)>6 and len({p["SPDXID"] for p in entries})==len(entries), "package IDs")
    rel = [{"spdxElementId":"SPDXRef-DOCUMENT","relationshipType":"DESCRIBES","relatedSpdxElement":"SPDXRef-Image"}]
    rel.extend({"spdxElementId":"SPDXRef-Image","relationshipType":"CONTAINS","relatedSpdxElement":p["SPDXID"]}
               for p in entries[1:])
    return {"spdxVersion":"SPDX-2.3", "dataLicense":"CC0-1.0", "SPDXID":"SPDXRef-DOCUMENT",
            "name":f"Core62L {version} software inventory",
            "documentNamespace":f"{REPO}/spdx/{version}/{checksum}/{created.replace(':','')}",
            "creationInfo":{"created":created,"creators":["Tool: Core62L scripts/sbom.py"],
            "comment":"Debian packages from dpkg status and board components from the SDK build. "
                      "Project overlays and individual files are outside this package inventory."},
            "packages":entries,"relationships":rel}


def generate(folder, version):
    report = json.loads(image.read(folder/"verified.json", image.MIB))
    candidate = None
    if "candidate" in report:
        candidate = (report["candidate"], report["sourceCommit"])
    expected = image.identity(candidate)
    image.require(version == (candidate[0] if candidate else "development"),
                  "inventory version does not match the built image")
    raw = folder/f"core62l-{version}.img"
    compressed = folder/f"core62l-{version}.img.xz"
    image.require(report["imageStructure"] is True and report["uncompressedBytes"]==2048*image.MIB,
                  "image was not verified")
    checksum = digest(compressed)
    image.require(report["sha256"][compressed.name]==checksum and report["sha256"][raw.name]==digest(raw),
                  "image bytes changed")
    with image.regular(raw) as stream:
        mbr = stream.read(512)
        size = image.u32(mbr,474)*512
        fs = image.Ext4(image.region(stream,image.u32(mbr,470)*512,size),size)
        image.require(fs.content(fs.lookup("/etc/core62l-release"), 65536) == expected,
                      "image identity mismatch")
        status = fs.content(fs.lookup("/var/lib/dpkg/status"),32*image.MIB).decode()
        inventory = audit_rootfs.packages(status)
    image.require(inventory.encode()==image.read(folder/"packages.tsv",8*image.MIB)
                  and image.sha(inventory.encode())==report["rootfs"]["packages_sha256"],"package list changed")
    created = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return document(version,report["version"],checksum,inventory,created)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder",type=Path)
    parser.add_argument("--version",default="development")
    args = parser.parse_args()
    doc = generate(args.folder,args.version)
    with (args.folder/f"core62l-{args.version}.spdx.json").open("x") as f:
        json.dump(doc,f,indent=2,sort_keys=True)
        f.write("\n")
    print("PASS SPDX 2.3",len(doc["packages"]),"entries")
