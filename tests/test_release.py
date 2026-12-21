# SPDX-License-Identifier: Apache-2.0
"""Exercise the CLI with synthetic XZ streams and isolated temporary fixtures."""
import hashlib
import json
import lzma
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CHECKER = Path(__file__).resolve().parents[1] / 'scripts' / 'check_release.py'
TAG, COMMIT = 'V1.0.0', 'a' * 40
REPO = 'inhandnet/Core62L'
PREFIX = f'https://github.com/{REPO}/releases/download/{TAG}/'
IMG, SPDX = f'core62l-{TAG}.img.xz', f'core62l-{TAG}.spdx.json'
from test_package_release import INVENTORY, sbom
RAW = b'fictional sample only\n' * 50000
XZ = lzma.compress(RAW)
ZERO = '0' * 64


def encode(data):
    return json.dumps(data, sort_keys=True).encode() + b'\n'


def digest(data):
    return hashlib.sha256(data).hexdigest()


class Sample:
    def __init__(self, directory):
        self.a, self.i = (Path(directory) / n for n in ('assets', 'inputs'))
        self.a.mkdir()
        self.i.mkdir()
        self.files = {IMG: XZ, 'CHANGELOG.en.md': b'Demo', 'CHANGELOG.zh.md': 'Demo'.encode()}
        for name in ('base.tar', 'compiler.tar'):
            (self.i / name).write_bytes(name.encode())
        self.lock = dict(tag=TAG, commit=COMMIT, requiredTests=['t1'], uncompressedBytes=len(RAW),
                         board='core62l', kernel='demo', build=True, imageStructure=True, hardwareBootTest=True,
                         rootfs=dict(file='base.tar', sha256=digest(b'base.tar'), tag='base-1'),
                         toolchain=dict(file='compiler.tar', sha256=digest(b'compiler.tar'),
                                        source='https://example.invalid/compiler.tar'))
        self.files.update({'packages.tsv': INVENTORY, 'SOURCE-OFFER.md': b'Synthetic only.'})
        self.lock.update(packagesSha256=digest(INVENTORY), sourceOfferSha256=digest(self.files['SOURCE-OFFER.md']))
        self.spdx = sbom.document(TAG, "demo", digest(XZ), INVENTORY.decode(), "2026-01-01T00:00:00Z")
        self.counts = dict(passed=1, failed=0, skipped=0)
        self.report = dict(tests=[dict(id='t1', item='synthetic', result='passed')], counts=self.counts.copy())
        self.image = dict(name=IMG, url=PREFIX+IMG, compression='xz',
                          uncompressedBytes=len(RAW), minimumCardBytes=len(RAW)*2)
        self.sbom = dict(name=SPDX, url=PREFIX+SPDX, format='SPDX-2.3', packages=len(self.spdx['packages']))
        self.hw = dict(result='passed', report=PREFIX+'validation.json', tests=self.counts)
        self.val = dict(build=True, imageStructure=True, hardwareBootTest=True, hardware=self.hw)
        self.meta = dict(schemaVersion=1, board='core62l', version=TAG,
                         source=dict(repository=REPO, tag=TAG, commit=COMMIT),
                         os=dict(name='Synthetic', codename='demo', desktop='demo', kernel='demo'),
                         checksums=PREFIX+'SHA256SUMS', image=self.image, sbom=self.sbom, validation=self.val,
                         rootfs=dict(file='base.tar', sha256=digest(b'base.tar')),
                         changelog={lang: PREFIX+f'CHANGELOG.{lang}.md' for lang in ('en', 'zh')})
        for key, name in (('sourceOffer','SOURCE-OFFER.md'), ('packageList','packages.tsv')):
            self.meta[key] = dict(name=name, url=PREFIX+name, sha256=digest(self.files[name]))
        self.sums = self.a/'SHA256SUMS'
        self.duplicate_json = False

    def save(self):
        # Rebuild the outer bindings for each logical mutation.
        self.files[SPDX] = encode(self.spdx)
        self.files['validation.json'] = encode(self.report)
        self.image.setdefault('bytes', len(self.files[IMG]))
        for obj, name in [(self.image, IMG), (self.sbom, SPDX), (self.hw, 'validation.json')]:
            obj.setdefault('sha256', digest(self.files[name]))
        self.lock.setdefault('reportSha256', self.hw['sha256'])
        self.lock.setdefault('testedImageSha256', self.image['sha256'])
        (self.i/'expected.json').write_bytes(encode(self.lock))
        self.files['release.json'] = encode(self.meta)
        if self.duplicate_json:
            self.files['release.json'] = b'{"board":"core62l",' + self.files['release.json'][1:]
        for name, data in self.files.items():
            (self.a/name).write_bytes(data)
        self.sums.write_text(''.join(f'{digest(data)}  {name}\n' for name, data in self.files.items()))


def bad_image_digest(s):
    # Metadata, SHA256SUMS and the test receipt agree, the file itself differs.
    old = digest(s.files[IMG])
    s.image.update(sha256=ZERO)
    old_release = digest(s.files['release.json'])
    s.lock.update(testedImageSha256=ZERO)
    (s.i/'expected.json').write_bytes(encode(s.lock))
    (s.a/'release.json').write_bytes(encode(s.meta))
    s.sums.write_text(s.sums.read_text().replace(old, ZERO).replace(old_release, digest(encode(s.meta))))


def link_image(sample, symbolic):
    src, dst = sample.i/'other', sample.a/IMG
    dst.rename(src)
    if symbolic:
        dst.symlink_to(src)
    else:
        dst.hardlink_to(src)


class LocalCheck(unittest.TestCase):
    def run_cli(self, expected, reason, *args):
        cmd = [sys.executable, '-B', str(CHECKER), *map(str, args)]
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        self.assertEqual(p.returncode, expected)
        self.assertEqual(p.stderr, '')
        result = json.loads(p.stdout)
        self.assertEqual(result['local'], ('PASS','FAIL','BLOCKED')[expected])
        self.assertEqual(result['scope'], 'local consistency only')
        for k in ('signature', 'board_execution', 'github_release'):
            self.assertEqual(result[k], 'INCONCLUSIVE')
        self.assertIs(result['publication_authorized'], False)
        if reason:
            self.assertIn(reason, result['reason'])
        else:
            self.assertEqual(result['board'], 'core62l')
            self.assertEqual(result['repository'], REPO)
            self.assertEqual(result['commit'], COMMIT)
            self.assertEqual(result['files_verified'], 8)
            self.assertEqual(result['reported_tests'], 1)
            self.assertEqual(result['decoded_bytes'], len(RAW))
            self.assertEqual(result['inputs_verified'], 2)
            self.assertEqual(result['sbom_packages'], 7)
        return p.stdout

    def test_repeat(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Sample(tmp)
            f.save()
            self.assertEqual(self.run_cli(0, '', f.a, f.i), self.run_cli(0, '', f.a, f.i))

    def test_missing_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.run_cli(2, 'existing directories', tmp, Path(tmp)/'missing')

    def test_no_arguments(self):
        self.run_cli(2, 'usage')


def register(label, status, why, change, *, after=False):
    def run(self):
        with tempfile.TemporaryDirectory() as tmp:
            sample = Sample(tmp)
            if not after:
                change(sample)
            sample.save()
            if after:
                change(sample)
            self.run_cli(status, why, sample.a, sample.i)
    setattr(LocalCheck, 'test_'+label, run)


for case in [
    ('offer_url', 1, 'attachment mismatch', lambda s:s.meta['sourceOffer'].update(url=PREFIX+IMG)),
    ('package_url', 1, 'attachment mismatch', lambda s:s.meta['packageList'].update(url=PREFIX+SPDX)),
    ('offer_lock', 1, 'independent digest', lambda s:s.lock.update(sourceOfferSha256=ZERO)),
    ('missing_package_lock', 2, 'missing field packagesSha256', lambda s:s.lock.pop('packagesSha256')),
    ('receipt_boot', 1, 'unconfirmed receipt', lambda s:s.lock.update(hardwareBootTest=False)),
    ('receipt_build', 1, 'unconfirmed receipt', lambda s:s.lock.update(build=False)),
    ('receipt_structure', 1, 'unconfirmed receipt', lambda s:s.lock.update(imageStructure=False)),
    ('receipt_missing', 2, 'missing field hardwareBootTest', lambda s:s.lock.pop('hardwareBootTest')),
    ('receipt_bool', 1, 'unconfirmed receipt', lambda s:s.lock.update(hardwareBootTest=1)),
    ('receipt_board', 1, 'receipt board', lambda s:s.lock.update(board='other')),
    ('receipt_kernel', 1, 'receipt kernel', lambda s:s.lock.update(kernel='other')),
    ('serial_item', 1, 'unsafe public test description', lambda s:s.report['tests'][0].update(item='serial number: DEMO')),
    ('host_item', 1, 'unsafe public test description', lambda s:s.report['tests'][0].update(item='demo.local')),
    ('serial_id', 1, 'test identifier', lambda s:s.report['tests'][0].update(id='SN-DEMO0000')),
    ('public_email', 1, 'unsafe public test description', lambda s:s.report['tests'][0].update(item='x@example.invalid')),
    ('public_ip', 1, 'unsafe public test description', lambda s:s.report['tests'][0].update(item='192.0.2.1')),
    ('public_mac', 1, 'unsafe public test description', lambda s:s.report['tests'][0].update(item='00:00:5e:00:53:01')),
    ('identifier', 1, 'test identifier', lambda s:s.report['tests'][0].update(id='bad/item')),
    ('unexpected_flag', 1, 'unexpected validation field', lambda s:s.val.update(details='sample')),
    ('unexpected_hardware', 1, 'unexpected hardware field', lambda s:s.hw.update(details='sample')),
    ('malformed_spdx', 1, 'SPDXID', lambda s:s.spdx['packages'][0].update(SPDXID='bad')),
    ('wrong_repo_url', 1, 'manifest URL', lambda s:s.meta.update(checksums='https://example.invalid/SHA256SUMS')),
    ('tag', 1, 'stable version', lambda s:s.lock.update(tag='V1.0.0-rc1')),
    ('commit', 1, 'commit record', lambda s:s.lock.update(commit='b'*40)),
    ('version', 1, 'board or version', lambda s:s.meta.update(version='V1.0.1')),
    ('repository', 1, 'repository', lambda s:s.meta['source'].update(repository='example/incorrect')),
    ('board', 1, 'board', lambda s:s.meta.update(board='incorrect-board')),
    ('duplicate', 1, 'duplicate key', lambda s:setattr(s,'duplicate_json',True)),
    ('source_path', 1, 'input name', lambda s:s.lock['rootfs'].update(file='../base.tar')),
    ('asset_path', 1, 'asset name', lambda s:s.image.update(name='../other.img.xz')),
    ('asset_url', 1, 'URL', lambda s:s.image.update(url='https://example.invalid/other.img.xz')),
    ('rootfs_tag', 1, 'release tags', lambda s:s.lock['rootfs'].update(tag=TAG)),
    ('rootfs_link', 1, 'rootfs binding', lambda s:s.meta['rootfs'].update(sha256=ZERO)),
    ('tool_source', 1, 'toolchain source', lambda s:s.lock['toolchain'].update(source='file:///data')),
    ('tool_origin', 2, 'missing field source', lambda s:s.lock['toolchain'].pop('source')),
    ('tool_hash', 1, 'input digest toolchain', lambda s:s.lock['toolchain'].update(sha256=ZERO)),
    ('build', 1, 'build or image structure failed', lambda s:s.val.update(build=False)),
    ('structure', 1, 'image structure', lambda s:s.val.update(imageStructure=False)),
    ('sbom', 2, 'missing field sbom', lambda s:s.meta.pop('sbom')),
    ('sbom_count', 1, 'SBOM count', lambda s:s.sbom.update(packages=3)),
    ('spdx', 1, 'SPDX version', lambda s:s.spdx.update(spdxVersion='SPDX-2.2')),
    ('kernel', 1, 'SBOM kernel', lambda s:s.spdx['packages'][1].update(versionInfo='other')),
    ('boot', 2, 'hardware boot not recorded', lambda s:s.val.update(hardwareBootTest=False)),
    ('negative_record', 1, 'hardware report failed', lambda s:(s.val.update(hardwareBootTest=False), s.hw.update(result='failed'))),
    ('duplicate_test', 1, 'required tests', lambda s:s.lock.update(requiredTests=['t1','t1'])),
    ('boot_type', 1, 'boolean', lambda s:s.val.update(hardwareBootTest=1)),
    ('failed_check', 1, 'unsuccessful test result', lambda s:s.report['tests'][0].update(result='failed')),
    ('absent_check', 2, 'missing required test', lambda s:s.lock.update(requiredTests=['t2'])),
    ('unbound_report', 1, 'report digest binding', lambda s:s.lock.update(reportSha256=ZERO)),
    ('unbound_image', 1, 'tested image binding', lambda s:s.lock.update(testedImageSha256=ZERO)),
    ('private_field', 1, 'unexpected report field', lambda s:s.report.update(notes='fictional')),
    ('report_type', 1, 'unexpected report field', lambda s:setattr(s,'report',[{}])),
    ('counts', 1, 'test counts', lambda s:s.counts.update(skipped=1)),
    ('size_absent', 2, 'missing field uncompressedBytes', lambda s:s.image.pop('uncompressedBytes')),
    ('size_locked', 1, 'build size mismatch', lambda s:s.lock.update(uncompressedBytes=1)),
    ('card', 1, 'insufficient card capacity', lambda s:s.image.update(minimumCardBytes=1)),
    ('too_large', 1, 'card capacity', lambda s:s.image.update(minimumCardBytes=2**53)),
    ('compressed', 1, 'compressed size', lambda s:s.image.update(bytes=1)),
    ('xz_bad', 1, 'compressed stream', lambda s:s.files.update({IMG:b'not an XZ stream'*4})),
    ('xz_short', 1, 'XZ truncated', lambda s:s.files.update({IMG:XZ[:-2]})),
    ('xz_extra', 1, 'trailing data', lambda s:s.files.update({IMG:XZ+XZ})),
    ('xz_raw', 1, 'decoded size below', lambda s:s.files.update({IMG:lzma.compress(RAW[:-1])})),
    ('xz_over', 1, 'decoded size above', lambda s:s.files.update({IMG:lzma.compress(RAW+b'x')})),
    ('image_ref', 1, 'manifest mismatch', lambda s:s.image.update(sha256=ZERO)),
]:
    register(*case)

for case in [
    ('no_lock', 2, 'missing file expected', lambda s:(s.i/'expected.json').unlink()),
    ('no_base', 2, 'missing file base', lambda s:(s.i/'base.tar').unlink()),
    ('no_image', 2, 'missing image', lambda s:(s.a/IMG).unlink()),
    ('no_sbom', 2, 'missing file '+SPDX, lambda s:(s.a/SPDX).unlink()),
    ('no_report', 2, 'missing file validation', lambda s:(s.a/'validation.json').unlink()),
    ('no_release', 2, 'missing file release', lambda s:(s.a/'release.json').unlink()),
    ('no_sums', 2, 'missing file SHA256SUMS', lambda s:s.sums.unlink()),
    ('repeat_hash', 1, 'duplicate', lambda s:s.sums.write_text(s.sums.read_text()*2)),
    ('escape_hash', 1, 'format', lambda s:s.sums.write_text(ZERO+'  ../bad\n')),
    ('digest_of_image', 1, 'image digest', bad_image_digest),
    ('bad_release', 1, 'manifest digest', lambda s:(s.a/'release.json').write_bytes(b'{}')),
    ('bad_log', 1, 'asset digest', lambda s:(s.a/'CHANGELOG.en.md').write_bytes(b'corrupt')),
    ('extra', 1, 'not listed', lambda s:(s.a/'extra').touch()),
    ('symbolic', 1, 'standalone regular file', lambda s:link_image(s,True)),
    ('hardlink', 1, 'standalone regular file', lambda s:link_image(s,False)),
]:
    register(*case, after=True)

if __name__ == '__main__':
    unittest.main(verbosity=2)
