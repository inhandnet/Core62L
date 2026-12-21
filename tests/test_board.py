# SPDX-License-Identifier: Apache-2.0
"""Ordinary files and mock identities only. No device access or privileges."""
import configparser
import importlib.util
import os
from pathlib import Path
import stat
import shutil
import struct
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "scripts"))
import build_image
from build_image import target_links
from unittest.mock import patch

BOARD = Path(__file__).resolve().parents[1] / 'rootfs/board'
SYSTEM = BOARD / 'etc/systemd/system'
SPEC = importlib.util.spec_from_file_location('grow', BOARD / 'usr/lib/core62l/grow.py')
g = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(g)


class Board(unittest.TestCase):
    def test_enrollment_watchdog(self):
        config = configparser.ConfigParser()
        config.read(BOARD / build_image.WATCHDOG)
        self.assertEqual(config.sections(), ['Manager'])
        self.assertEqual(dict(config['Manager']), {'runtimewatchdogsec': '30s',
                                                  'rebootwatchdogsec': 'off'})

    def test_invalid_watchdog_overlay(self):
        with tempfile.TemporaryDirectory() as d, patch.object(build_image, 'ROOT', Path(d)):
            files = Path(d) / 'rootfs'
            for name in ('board', 'enroll'):
                shutil.copytree(BOARD.parent / name, files / name, symlinks=True)
            conf = files / 'board' / build_image.WATCHDOG
            original = conf.read_bytes()
            for i, content in enumerate((original.splitlines(keepends=True)[0],
                                         original.replace(b'30s', b'off'),
                                         original.replace(b'Manager', b'Service'),
                                         original + b'RuntimeWatchdogSec=off\n',
                                         original.replace(b'RebootWatchdogSec=off', b''),
                                         None)):
                with self.subTest(case=i):
                    if content is None:
                        conf.unlink()
                    else:
                        conf.write_bytes(content)
                    tree = Path(d) / str(i)
                    reason = 'incomplete first-boot' if content is None else 'invalid watchdog'
                    with self.assertRaisesRegex(ValueError, reason):
                        build_image.overlay(tree, {}, lambda path: (tree / path).mkdir(
                            parents=True, exist_ok=True))

    def test_network(self):
        network = BOARD / 'etc/systemd/network'
        for number, filename in enumerate(('10-core62l-primary', '11-core62l-direct')):
            config = configparser.ConfigParser()
            config.read(network / (filename + '.network'))
            self.assertEqual(config['Match']['Name'].split(), [f'eth{number}', f'end{number}'])
            opts = config['Network']
            if number == 0:
                self.assertEqual(dict(opts), {'dhcp': 'ipv4'})
            else:
                self.assertEqual(opts['Address'], '192.168.4.100/24')
                for field in ('DHCP', 'IPv6AcceptRA', 'DNSDefaultRoute'):
                    self.assertFalse(opts.getboolean(field, True))
                self.assertNotIn('Gateway', opts)
                self.assertNotIn('DNS', opts)
        self.assertEqual(target_links()['etc/resolv.conf'],
                         '/run/systemd/resolve/stub-resolv.conf')
        self.assertEqual(target_links()['etc/systemd/system/multi-user.target.wants/systemd-networkd.service'],
                         '/usr/lib/systemd/system/systemd-networkd.service')

    def test_enrollment_boundary(self):
        for unit in ('systemd-networkd.service', 'systemd-networkd.socket',
                     'docker.service', 'docker.socket', 'containerd.service',
                     'systemd-resolved.service', 'avahi-daemon.socket',
                     'avahi-daemon.service', 'wpa_supplicant.service'):
            gate = SYSTEM / (unit + '.d/50-core62l.conf')
            self.assertIn(f'ConditionPathExists={g.READY}', gate.read_text().splitlines())
        unit = (SYSTEM / 'core62l-grow.service').read_text()
        self.assertIn('DefaultDependencies=no', unit)
        self.assertIn(f'ConditionPathExists=!{g.READY}', unit)
        self.assertIn('Before=core62l-enroll.service', unit)
        self.assertNotIn('WantedBy=', unit)


class Identify(unittest.TestCase):
    """Substitute every absolute path with a path under the temporary tree."""
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.disk = disk = root / 'sys/block/mmcblk1'
        self.mount = root / 'proc/self/mountinfo'
        self.boot = disk / 'mmcblk1p1'
        self.kernel = disk / 'mmcblk1p2'
        nodes = {}
        for i, part in enumerate((disk, self.boot, self.kernel)):
            (part / 'holders').mkdir(parents=True)
            (part / 'dev').write_text(f'179:{i}')
            (part / 'ro').write_text('0')
            nodes[root / 'dev' / part.name] = os.makedev(179, i)
            if i:
                (part / 'partition').write_text(str(i))
                link = root / f'sys/dev/block/179:{i}'
                link.parent.mkdir(parents=True, exist_ok=True)
                link.symlink_to(part)
        (disk / 'device').mkdir()
        (disk / 'queue').mkdir()
        self.compatible = root / 'proc/device-tree/compatible'
        self.compatible.parent.mkdir(parents=True)
        self.compatible.write_bytes(b'inhand,core62l-evm\0inhand,core62l\0ti,am62l3\0')
        self.mount.parent.mkdir()
        self.mount.write_text('1 0 179:2 / / rw - ext4 /dev/root rw\n'
                              '2 1 179:1 / /boot/firmware rw - vfat /dev/mmcblk1p1 rw\n')
        for path, val in {'device/type': 'SD', 'diskseq': '5', 'queue/logical_block_size': 512,
                          'size': 2*g.IMAGE, 'mmcblk1p1/start': g.FAT, 'mmcblk1p1/size': g.ROOT-g.FAT,
                          'mmcblk1p2/start': g.ROOT, 'mmcblk1p2/size': g.INITIAL}.items():
            (disk / path).write_text(str(val))
        self.ready = root / 'ready'
        self.patches = [patch.object(g, 'Path', lambda s: root / s.lstrip('/')),
                        patch.object(g, 'READY', self.ready),
                        patch.object(Path, 'lstat', lambda path: SimpleNamespace(
                            st_mode=stat.S_IFBLK, st_rdev=nodes[path]))]
        for item in self.patches:
            item.start()
            self.addCleanup(item.stop)

    def test_sd_root(self):
        info, size = g.identify()
        self.assertEqual(info[0].name, 'mmcblk1')
        self.assertEqual(info[1].name, 'mmcblk1p2')
        self.assertEqual(size, g.INITIAL)

    def test_refuse_identity_mismatches(self):
        for path, value in [(self.disk / 'device/type', 'MMC'), (self.kernel / 'ro', '1'),
                            (self.disk / 'queue/logical_block_size', '4096'),
                            (self.boot / 'start', '0'), (self.kernel / 'start', '1'),
                            (self.kernel / 'dev', '179:8'), (self.compatible, 'other'),
                            (self.mount, self.mount.read_text() * 2),
                            (self.mount, self.mount.read_text().replace(' vfat ', ' ext4 ')),
                            (self.mount, self.mount.read_text().replace(' rw ', ' ro '))]:
            with self.subTest(field=path.name):
                prior = path.read_bytes()
                path.write_text(value)
                with self.assertRaises(ValueError):
                    g.identify()
                path.write_bytes(prior)
        self.ready.touch()
        with self.assertRaises(ValueError):
            g.identify()

    def test_extra_partition_or_holder(self):
        (self.kernel / 'holders/dm-0').touch()
        with self.assertRaises(ValueError):
            g.identify()
        (self.kernel / 'holders/dm-0').unlink()
        (self.disk / 'mmcblk1p3').mkdir()
        (self.disk / 'mmcblk1p3/partition').write_text('3')
        with self.assertRaises(ValueError):
            g.identify()


class Growth(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.disk = Path(folder.name) / 'card.bin'
        self.root = Path(folder.name) / 'root.bin'
        self.total = 2*g.IMAGE
        self.initial()

    def initial(self):
        self.current = g.INITIAL
        mbr = bytearray(512)
        mbr[440:444] = bytes.fromhex('0100316c')
        mbr[446:478] = bytes.fromhex('800000000c0000000008000000000200'
                                     '00000000830000000008020000f83d00')
        mbr[510:] = b'\x55\xaa'
        with self.disk.open('wb') as fp:
            fp.write(mbr)
            fp.seek(2048*512 + 28)
            fp.write(struct.pack('<II', 2048, 131072))
            fp.seek(2048*512 + 67)
            fp.write(bytes.fromhex('0100316c') + b'BOOT       FAT32   ')
            fp.seek(2048*512 + 510)
            fp.write(b'\x55\xaa')
            fp.truncate(self.total*512)
        sb = bytearray(1024)
        sb[4:8] = struct.pack('<I', 507648)
        sb[24] = 2
        sb[56:58] = b'\x53\xef'
        sb[104:120] = bytes.fromhex('6c3100010deb4eb18a00000000000002')
        sb[120:126] = b'rootfs'
        self.root.write_bytes(bytes(1024) + sb)

    def test_layout_rejections(self):
        for at, data in [(440,b'BAD!'), (446,b'\0'), (450,b'\x83'), (466,b'\xee'),
                         (470,b'\1'), (474,b'\1'), (478,b'\1'), (510,b'\0'),
                         (512,b'EFI PART'), ((self.total-1)*512,b'EFI PART'),
                         ((g.IMAGE-1)*512,b'EFI PART'), (2048*512+67,b'\0')]:
            with self.subTest(offset=at), self.disk.open('r+b') as fp:
                fp.seek(at)
                original = fp.read(len(data))
                fp.seek(at)
                fp.write(data)
                with self.assertRaises(ValueError):
                    g.mbr_size(fp, self.total)
                fp.seek(at)
                fp.write(original)
        for size in (g.IMAGE-1, 2**32+1):
            with self.disk.open('rb') as fp, self.assertRaises(ValueError):
                g.mbr_size(fp, size)
        with patch.object(g.subprocess, 'check_output', return_value=b'dos 0x1fe\ngpt 0x200'):
            with self.assertRaises(ValueError):
                g.table(self.disk, self.total)
        self.root.write_bytes(bytes(2048))
        with self.assertRaises(ValueError):
            g.filesystem(self.root)

    def simulate(self, stop=None, noop=None, swap=False):
        self.called = []
        target = self.total - g.ROOT
        def identity():
            seq = '2' if swap and self.called else '1'
            return (self.disk, self.root, self.total, seq, ('179:1', '179:2')), self.current
        def run(args, **kwargs):
            name = Path(args[0]).name
            self.called.append(name)
            if name == noop:
                return
            if name == 'sfdisk':
                self.assertEqual(args[-3:], ['-N', '2', self.disk])
                for option in ('--wipe', '--wipe-partitions'):
                    self.assertEqual(args[args.index(option) + 1], 'never')
                self.assertNotIn('--force', args)
                self.assertEqual(kwargs['input'], f'size={target}\n'.encode())
                with self.disk.open('r+b') as fp:
                    fp.seek(474)
                    fp.write(struct.pack('<I',target))
            elif name == 'partx':
                self.assertEqual(args[1:], ['--update','--nr','2:2',self.disk])
                self.current = target
            elif name == 'resize2fs':
                self.assertEqual(args[1:], [self.root])
                with self.root.open('r+b') as fp:
                    fp.seek(1028)
                    fp.write(struct.pack('<I',target//8))
            else:
                self.fail('unexpected command')
            if stop == name:
                raise subprocess.CalledProcessError(1, args)
        with patch.object(g,'identify',identity), patch.object(g.os,'sync'), \
                patch.object(g.subprocess,'check_output',return_value=b'dos  0x1fe'), \
                patch.object(g.subprocess,'run',side_effect=run):
            g.grow()
        return self.called

    def test_restarts_and_repeat(self):
        for i, step in enumerate(['sfdisk','partx','resize2fs']):
            with self.subTest(after=step):
                self.initial()
                with self.assertRaises(subprocess.CalledProcessError):
                    self.simulate(stop=step)
                self.assertEqual(self.simulate(), ['sfdisk','partx','resize2fs'][i+1:])
                self.assertEqual(self.simulate(), [])

    def test_false_success(self):
        all_steps = ['sfdisk', 'partx', 'resize2fs']
        for i, step in enumerate(all_steps):
            self.initial()
            with self.subTest(step=step), self.assertRaises(ValueError):
                self.simulate(noop=step)
            self.assertEqual(self.called, all_steps[:i+1])

    def test_changed_disk_sequence(self):
        with self.assertRaises(ValueError):
            self.simulate(swap=True)
        self.assertEqual(self.called, ['sfdisk'])

    def test_no_enlargement_of_abnormal_root(self):
        for blocks in (507647, 507649):
            self.initial()
            with self.root.open('r+b') as fp:
                fp.seek(1028)
                fp.write(struct.pack('<I', blocks))
            with self.subTest(blocks=blocks), self.assertRaises(ValueError):
                self.simulate()
            self.assertEqual(self.called, [])

    def test_no_space(self):
        self.total = g.IMAGE
        self.initial()
        self.assertEqual(self.simulate(), [])

    def test_growth(self):
        for total in (g.IMAGE+4096, g.IMAGE+16401):
            self.total = total
            self.initial()
            self.assertEqual(self.simulate(), ['sfdisk','partx','resize2fs'])
            self.assertEqual(self.simulate(), [])

    def test_wrong_kernel_size(self):
        self.current += 1
        with self.assertRaises(ValueError):
            self.simulate()
        self.assertEqual(self.called, [])

    @unittest.skipUnless(all(Path('/usr/sbin', s).is_file() for s in ('sfdisk','wipefs')),
                         'requires fdisk and util-linux')
    def test_real_sfdisk_regular_file(self):
        self.assertTrue(self.disk.is_file() and not self.disk.is_symlink())
        self.assertEqual(g.table(self.disk, self.total), g.INITIAL)
        g.extend(self.disk, self.total-g.ROOT)
        self.assertEqual(g.table(self.disk, self.total), self.total-g.ROOT)
