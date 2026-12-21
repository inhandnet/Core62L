#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check the local Core62L release candidate against separate build and test inputs.

Run python3 scripts/check_release.py ASSETS INPUTS on a stable Linux snapshot.
ASSETS contains the image, release.json, flat SHA256SUMS, SPDX JSON, validation.json
and both changelogs. INPUTS contains the original rootfs, compiler archive and
an independent expected.json. See tests/test_release.py for a synthetic example.
Exit 0 for local consistency, 1 for invalid data or 2 for missing data.
No downloads, extraction to disk, signature verification, device tests or publishing.
"""
import hashlib
import json
import lzma
import math
import os
import re
import stat
import sys
from pathlib import Path

if __package__:
    from .public_text import contains_identifier
else:
    from public_text import contains_identifier
from urllib.parse import urlsplit

REPO = 'inhandnet/Core62L'
BOARD = 'core62l'
TAG = re.compile(r'V(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)')
NAME = re.compile(r'[a-zA-Z0-9_-][a-zA-Z0-9._-]*')
BLOCK = 1024 * 1024


class Missing(Exception):
    pass


class Invalid(Exception):
    pass


def check(condition, field):
    if not condition:
        raise Invalid(field)


def field(obj, key):
    check(isinstance(obj, dict), 'expected object for ' + key)
    if key not in obj or obj[key] is None:
        raise Missing('missing field ' + key)
    return obj[key]


def number(value, label):
    check(type(value) is int and 0 < value < 2**53, label)
    return value


def filename(value, label):
    check(isinstance(value, str) and NAME.fullmatch(value) and len(value) <= 255, label)
    return value


def nonempty(value, label):
    check(isinstance(value, str) and value.strip(), label)
    return value


def unique(items):
    out = {}
    for key, value in items:
        check(key not in out, 'JSON duplicate key')
        out[key] = value
    return out


def decode(data):
    try:
        return json.loads(data.decode('utf-8'), object_pairs_hook=unique,
                          parse_constant=lambda _: fail_json(),
                          parse_float=lambda s: finite(float(s)))
    except (UnicodeError, ValueError, RecursionError):
        raise Invalid('JSON format') from None


def fail_json():
    raise Invalid('JSON nonfinite number')


def finite(n):
    if not math.isfinite(n):
        fail_json()
    return n


def read(folder, name, *, limit=None):
    """Open only single-component, regular files. Bound in-memory metadata."""
    filename(name, 'unsafe filename')
    path = folder / name
    try:
        info = path.lstat()
    except FileNotFoundError:
        raise Missing('missing file ' + name) from None
    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'asset must be a standalone regular file')
    if limit is not None:
        check(info.st_size <= limit, 'metadata too large')
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, 'rb') as stream:
        opened = os.fstat(fd)
        check(os.path.samestat(info, opened), 'asset changed')
        if limit is None:
            return hashlib.file_digest(stream, 'sha256').hexdigest(), opened.st_size
        data = stream.read(limit+1)
        check(len(data) == opened.st_size, 'metadata length changed')
        return data


def xz_bytes(folder, name, claimed, expected, length):
    """Decode exactly one XZ stream in memory-bounded chunks; never extract to disk."""
    decoder = lzma.LZMADecompressor(format=lzma.FORMAT_XZ, memlimit=256*BLOCK)
    raw = 0
    digest = hashlib.sha256()
    try:
        info = (folder/name).lstat()
    except FileNotFoundError:
        raise Missing('missing image') from None
    check(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, 'image must be a standalone regular file')
    check(info.st_size == length,'image compressed size')
    with os.fdopen(os.open(folder/name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), 'rb') as stream:
        check(os.path.samestat(info, os.fstat(stream.fileno())), 'image changed')
        while not decoder.eof:
            chunk = b''
            if decoder.needs_input:
                chunk = stream.read(BLOCK)
                check(chunk, 'XZ truncated')
                digest.update(chunk)
            raw += len(decoder.decompress(chunk, max_length=BLOCK))
            check(raw <= claimed, 'decoded size above expected')
        check(not decoder.unused_data and not stream.read(1), 'XZ trailing data')
    check(raw == claimed, 'decoded size below expected')
    check(digest.hexdigest() == expected, 'image digest')
    return raw


def validate_results(report, hardware):
    """Apply the same result, privacy and count checks locally and at publication."""
    check(isinstance(report,dict) and set(report) <= {'tests','counts'}, 'unexpected report field')
    tests = field(report,'tests')
    check(isinstance(tests,list) and tests, 'test list')
    seen = set()
    for row in tests:
        ident = nonempty(field(row,'id'),'test identifier')
        title = nonempty(field(row,'item'),'test item')
        check(re.fullmatch(r'[A-Za-z0-9_-]{1,64}', ident) and not contains_identifier(ident), 'test identifier')
        check(len(title) <= 160 and title.isprintable() and not contains_identifier(title) and
              not re.search(r'@|://|(?:\d+\.){3}\d+|(?:[a-f0-9]{2}[:-]){5}[a-f0-9]{2}', title, re.I),
              'unsafe public test description')
        check(set(row) <= {'id','item','result'} and ident not in seen, 'duplicate or unapproved test field')
        check(field(row,'result') == 'passed','unsuccessful test result')
        seen.add(ident)
    counts = {'passed':len(seen),'failed':0,'skipped':0}
    for values in [field(hardware,'tests'), report.get('counts',counts)]:
        check(values == counts and all(type(n) is int for n in values.values()),'test counts')
    return seen


def validate_inventory(folder, release, hashes, lock=None):
    """Compare the complete inventory with exact attachment names and signed digests."""
    if __package__:
        from . import sbom
    else:
        import sbom

    tag = field(release, 'version')
    prefix = f'https://github.com/{REPO}/releases/download/{tag}/'
    image = f'{BOARD}-{tag}.img.xz'
    spdx = f'{BOARD}-{tag}.spdx.json'
    kernel = field(field(release, 'os'), 'kernel')
    for key, name in [('image', image), ('sbom', spdx),
                      ('sourceOffer', 'SOURCE-OFFER.md'), ('packageList', 'packages.tsv')]:
        obj = field(release, key)
        check(field(obj, 'name') == name and field(obj, 'url') == prefix + name and
              field(obj, 'sha256') == hashes.get(name), key + ' attachment mismatch')
    if lock is not None:
        for key, name in [('packagesSha256', 'packages.tsv'), ('sourceOfferSha256', 'SOURCE-OFFER.md')]:
            check(field(lock, key) == hashes[name], name + ' independent digest')
    manifest = read(folder, 'packages.tsv', limit=8*BLOCK).decode('ascii')
    offer = read(folder, 'SOURCE-OFFER.md', limit=2*BLOCK).decode('utf-8')
    check(offer.strip() and '\0' not in offer, 'source offer')
    doc = decode(read(folder, spdx, limit=64*BLOCK))
    created = field(field(doc, 'creationInfo'), 'created')
    try:
        expected = sbom.document(tag, kernel, hashes[image], manifest, created)
    except (ValueError, TypeError):
        raise Invalid('invalid packages.tsv or inventory metadata') from None
    check(field(release['sbom'], 'format') == 'SPDX-2.3' and
          number(field(release['sbom'], 'packages'), 'SBOM count') == len(expected['packages']) and
          json.dumps(doc, sort_keys=True) == json.dumps(expected, sort_keys=True),
          'SPDX inventory, relationships or image digest')


def inspect(assets, inputs):
    for folder in (assets, inputs):
        check(not folder.is_symlink(), 'directory must not be a symlink')
        if not folder.is_dir():
            raise Missing('existing directories required for assets and build inputs')
    check(not os.path.samefile(assets, inputs), 'separate asset and input directories required')
    lock = decode(read(inputs, 'expected.json', limit=BLOCK))
    for flag in ('build', 'imageStructure', 'hardwareBootTest'):
        check(field(lock, flag) is True, 'unconfirmed receipt ' + flag)
    check(field(lock, 'board') == BOARD, 'receipt board')
    tag = field(lock, 'tag')
    check(isinstance(tag,str) and TAG.fullmatch(tag), 'stable version')
    commit = field(lock, 'commit')
    check(isinstance(commit,str) and re.fullmatch('[a-f0-9]{40}', commit), 'full commit')
    prefix = 'https://github.com/' + REPO + '/releases/download/' + tag + '/'
    sums = read(assets, 'SHA256SUMS', limit=2*BLOCK)
    entries = {}
    lines = sums.decode('ascii').replace('\r\n','\n').removesuffix('\n')
    for line in lines.split('\n'):
        m = re.fullmatch(r'([a-f0-9]{64})  ([a-zA-Z0-9._-]+)', line)
        check(m, 'SHA256SUMS format')
        name = filename(m[2], 'SHA256SUMS path')
        check(name != 'SHA256SUMS' and name not in entries, 'SHA256SUMS duplicate or recursive entry')
        entries[name] = m[1]

    def metadata(name, limit=2*BLOCK):
        data = read(assets, name, limit=limit)
        check(entries.get(name) == hashlib.sha256(data).hexdigest(), name+' manifest digest')
        return decode(data)

    release = metadata('release.json')
    source = field(release, 'source')
    check(number(field(release, 'schemaVersion'), 'schemaVersion') == 1, 'schemaVersion')
    check(field(release,'board') == BOARD and field(release,'version') == tag, 'board or version')
    check(field(source,'repository') == REPO and field(source,'tag') == tag and
          field(source,'commit') == commit, 'repository, tag or commit record')
    check(field(release,'checksums') == prefix+'SHA256SUMS', 'manifest URL')
    system = field(release,'os')
    for k in ('name','codename','desktop','kernel'):
        nonempty(field(system,k), 'os.'+k)
    check(field(lock, 'kernel') == system['kernel'], 'receipt kernel')

    def reference(obj, suffix):
        name = filename(field(obj,'name'), 'asset name')
        check(name.endswith(suffix) and field(obj,'url') == prefix+name, 'asset extension or URL')
        if not (assets/name).is_symlink() and not (assets/name).exists():
            if suffix == '.img.xz':
                raise Missing('missing image')
            raise Missing('missing file '+name)
        check(name in entries and entries[name] == field(obj,'sha256'), 'asset manifest mismatch')
        return name

    image = field(release,'image')
    img = reference(image,'.img.xz')
    check(field(image,'compression') == 'xz', 'image compression')
    length = number(field(image,'bytes'),'compressed size')
    size = number(field(image,'uncompressedBytes'),'decoded size')
    check(number(field(image,'minimumCardBytes'),'card capacity') >= size, 'insufficient card capacity')
    check(number(field(lock,'uncompressedBytes'),'expected decoded size') == size, 'build size mismatch')

    sbom = field(release,'sbom')
    spdx = reference(sbom,'.spdx.json')
    doc = metadata(spdx,64*BLOCK)
    check(field(sbom,'format') == field(doc,'spdxVersion') == 'SPDX-2.3', 'SPDX version')
    packages = field(doc,'packages')
    check(isinstance(packages,list) and len(packages) == number(field(sbom,'packages'),'SBOM count'), 'SBOM count')
    ids = set()
    for item in packages:
        ident = nonempty(field(item,'SPDXID'),'SPDXID')
        check(ident.startswith('SPDXRef-') and ident not in ids,'SPDXID invalid or duplicate')
        ids.add(ident)
        nonempty(field(item,'name'),'package name')
    check(any(p['name']==img and p.get('versionInfo')==tag for p in packages), 'SBOM image or version')
    check(any(p['name']=='linux' and p.get('versionInfo')==system['kernel'] for p in packages), 'SBOM kernel')

    # Public test summary contains no raw logs. Compare to independent test receipt.
    val = field(release,'validation')
    check(field(val,'build') is True and field(val,'imageStructure') is True, 'build or image structure failed')
    boot = field(val,'hardwareBootTest')
    if boot is False:
        if isinstance(val.get('hardware'),dict) and val['hardware'].get('result') == 'failed':
            raise Invalid('hardware report failed')
        raise Missing('hardware boot not recorded')
    check(boot is True,'board flag must be boolean')
    check(set(val) <= {'build','imageStructure','hardwareBootTest','hardware'}, 'unexpected validation field')
    hardware = field(val,'hardware')
    check(isinstance(hardware,dict) and set(hardware) <= {'report','result','sha256','tests'},
          'unexpected hardware field')
    check(field(hardware,'report') == prefix+'validation.json' and
          field(hardware,'result') == 'passed','hardware report URL or result')
    report = metadata('validation.json')
    check(field(hardware,'sha256') == entries['validation.json'] == field(lock,'reportSha256'), 'report digest binding')
    check(field(lock,'testedImageSha256') == image['sha256'], 'tested image binding')
    seen = validate_results(report, hardware)
    required = field(lock,'requiredTests')
    check(isinstance(required,list) and required and
          all(isinstance(t,str) and t.strip() for t in required) and
          len(set(required)) == len(required), 'required tests')
    if set(required) - seen:
        raise Missing('missing required test')

    for lang in ('en','zh'):
        name = 'CHANGELOG.'+lang+'.md'
        check(field(field(release,'changelog'),lang) == prefix+name, 'changelog URL')
        if not (assets/name).exists():
            raise Missing('missing '+name)
        check(name in entries,'changelog not listed')

    # Reject undeclared extra files instead of opening them.
    check(not ({f.name for f in assets.iterdir()}-set(entries)-{'SHA256SUMS'}),'asset not listed')
    for name,expected in entries.items():
        if name == img:
            continue
        actual, n = read(assets,name)
        check(actual == expected and n>0, 'asset digest mismatch or empty file')
    input_names = {'expected.json'}
    for kind in ('rootfs','toolchain'):
        obj = field(lock,kind)
        name = filename(field(obj,'file'),'build input name')
        check(name not in input_names,'duplicate build input')
        input_names.add(name)
        checksum, n = read(inputs,name)
        check(n>0 and field(obj,'sha256')==checksum, 'input digest '+kind)
        if kind == 'rootfs':
            ref = nonempty(field(obj,'tag'),'rootfs tag')
            check(ref == ref.strip() and not ref.startswith('V'), 'build inputs must not use release tags')
            check(field(field(release,'rootfs'),'file')==name and
                  field(release['rootfs'],'sha256')==checksum, 'rootfs binding')
        else:
            source = nonempty(field(obj,'source'),'toolchain source')
            try:
                url = urlsplit(source)
                check(url.scheme == 'https' and url.hostname and url.username is None and
                      url.port in (None,443) and not url.query and not url.fragment and
                      not any(c.isspace() for c in source), 'toolchain source')
            except ValueError:
                raise Invalid('toolchain source') from None
    raw = xz_bytes(assets,img,size,entries[img],length)
    validate_inventory(assets, release, entries, lock)
    check(set(entries) == {img, spdx, 'release.json', 'validation.json', 'packages.tsv',
                           'SOURCE-OFFER.md', 'CHANGELOG.en.md', 'CHANGELOG.zh.md'},
          'unexpected release asset')
    return {'board':BOARD,'repository':REPO,'commit':commit,'version':tag,'files_verified':len(entries),'image_bytes':length,'decoded_bytes':raw,
            'sbom_packages':len(ids),'reported_tests':len(seen),'inputs_verified':2}


def main(args):
    report = {'scope':'local consistency only','signature':'INCONCLUSIVE',
              'board_execution':'INCONCLUSIVE','github_release':'INCONCLUSIVE',
              'publication_authorized':False}
    try:
        if len(args)!=2:
            raise Missing('usage: python3 scripts/check_release.py ASSETS INPUTS')
        report.update(inspect(*map(Path,args)))
        status,rc = 'PASS',0
    except Missing as e:
        status,rc = 'BLOCKED',2
        report['reason'] = str(e)
    except Invalid as e:
        status,rc = 'FAIL',1
        report['reason'] = str(e)
    except (OSError, UnicodeError, lzma.LZMAError) as e:
        status,rc = 'FAIL',1
        report['reason'] = 'invalid file or compressed stream '+type(e).__name__
    print(json.dumps({'local':status,**report},ensure_ascii=False))
    return rc


if __name__=='__main__':
    sys.exit(main(sys.argv[1:]))
