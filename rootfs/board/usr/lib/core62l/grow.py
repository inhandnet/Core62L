#!/usr/bin/python3 -IB
# SPDX-License-Identifier: Apache-2.0
"""First boot only. Dedicated Core62L SD images own all unallocated tail space."""
import os
from pathlib import Path
import re
import stat
import struct
import subprocess
import sys


SECTOR = 512
FAT = 2048
ROOT = 65 * 2048
INITIAL = 1983 * 2048
IMAGE = ROOT + INITIAL
READY = Path('/var/lib/core62l-enroll/ready')


def need(ok, why):
    if not ok:
        raise ValueError(why)


def mounted(text, dest, fs):
    rows = [line.split() for line in text.splitlines()]
    matches = [row for row in rows if len(row) > 6 and row[4] == dest]
    need(len(matches) == 1, 'missing or ambiguous mount ' + dest)
    row = matches[0]
    need(row[3] == '/' and 'rw' in row[5].split(',') and row[row.index('-') + 1] == fs,
         'unexpected mount options for ' + dest)
    need(bool(re.fullmatch('[0-9]+:[0-9]+', row[2])), 'invalid device number')
    return row[2]


def devno(number):
    return f'{os.major(number)}:{os.minor(number)}'


def value(path):
    return path.read_text(encoding='ascii').strip()


def identify():
    compat = Path('/proc/device-tree/compatible').read_bytes().split(b'\0')
    need(compat[:2] == [b'inhand,core62l-evm', b'inhand,core62l'], 'unexpected board')
    need(not os.path.lexists(READY), 'already enrolled')
    mounts = Path('/proc/self/mountinfo').read_text(encoding='utf-8', errors='surrogateescape')
    ids = (mounted(mounts, '/boot/firmware', 'vfat'), mounted(mounts, '/', 'ext4'))
    parts = [(Path('/sys/dev/block') / item).resolve(strict=True) for item in ids]
    disk = parts[1].parent
    name = disk.name
    need(re.fullmatch(r'mmcblk[0-9]+', name) and value(disk / 'device/type') == 'SD',
         'root is not on SD')
    need(parts == [disk / (name + suffix) for suffix in ('p1', 'p2')], 'unexpected SD layout')
    need({p.parent for p in disk.glob(name + 'p*/partition')} == set(parts), 'extra SD partition')
    for i, part in enumerate(parts, 1):
        need(value(part / 'partition') == str(i) and value(part / 'dev') == ids[i-1],
             'invalid SD partition identity')
    for item in [disk, *parts]:
        node = (Path('/dev') / item.name).lstat()
        need(stat.S_ISBLK(node.st_mode) and devno(node.st_rdev) == value(item / 'dev'),
             'unexpected block node')
        need(value(item / 'ro') == '0' and not any((item / 'holders').iterdir()),
             'read-only or claimed block node')
    need(value(disk / 'queue/logical_block_size') == '512', 'unsupported sector size')
    need(value(parts[0] / 'start') == str(FAT) and value(parts[0] / 'size') == str(ROOT-FAT)
         and value(parts[1] / 'start') == str(ROOT), 'unexpected partition boundaries')
    # diskseq detects media changes during a run. Card identifiers are never logged.
    return (Path('/dev') / name, Path('/dev') / parts[1].name, int(value(disk / 'size')),
            value(disk / 'diskseq'), ids), int(value(parts[1] / 'size'))


def read_at(fp, start, count):
    fp.seek(start)
    data = fp.read(count)
    need(len(data) == count, 'short device read')
    return data


def mbr_size(fp, total):
    need(IMAGE <= total <= 2**32, 'unsupported SD capacity')
    mbr = read_at(fp, 0, SECTOR)
    length = struct.unpack_from('<I', mbr, 474)[0]
    need(length in (INITIAL, total-ROOT), 'unexpected partition size')
    expected = bytearray(SECTOR)
    struct.pack_into('<I', expected, 440, 0x6c310001)
    struct.pack_into('<B3xB3xII', expected, 446, 128, 12, FAT, ROOT-FAT)
    struct.pack_into('<B3xB3xII', expected, 462, 0, 131, ROOT, length)
    expected[510:] = b'\x55\xaa'
    if length != INITIAL:
        # sfdisk may populate obsolete CHS fields when growing partition 2.
        expected[463:466], expected[467:470] = mbr[463:466], mbr[467:470]
    need(mbr == expected, 'not the Core62L MBR')
    for lba in (1, IMAGE-1, total-1):
        need(read_at(fp, lba*SECTOR, 8) != b'EFI PART', 'conflicting GPT')
    fat = read_at(fp, FAT*SECTOR, SECTOR)
    need(fat[67:90] == b'\x01\x001lBOOT       FAT32   ' and fat[510:] == b'\x55\xaa'
         and struct.unpack_from('<II', fat, 28) == (FAT, ROOT-FAT), 'invalid boot filesystem')
    return length


def ext_size(fp):
    sb = read_at(fp, 1024, 1024)
    need(sb[56:58] == b'\x53\xef' and sb[104:120] == bytes.fromhex('6c3100010deb4eb18a00000000000002')
         and sb[120:136] == b'rootfs'.ljust(16, b'\0'), 'invalid root filesystem')
    need(struct.unpack_from('<I', sb, 24)[0] == 2 and not any(sb[336:340]),
         'unsupported filesystem geometry')
    return struct.unpack_from('<I', sb, 4)[0]


def table(path, total):
    output = subprocess.check_output(['/usr/sbin/wipefs', '--no-act', '--noheadings',
                                      '--output', 'TYPE,OFFSET', path])
    need(output.split() == [b'dos', b'0x1fe'], 'unexpected disk signatures')
    with open(path, 'rb', buffering=0) as fp:
        return mbr_size(fp, total)


def filesystem(path):
    with open(path, 'rb', buffering=0) as fp:
        return ext_size(fp)


def extend(path, target):
    subprocess.run(['/usr/sbin/sfdisk', '--quiet', '--lock=nonblock', '--no-reread',
                    '--no-tell-kernel', '--wipe', 'never', '--wipe-partitions', 'never',
                    '-N', '2', path], input=f'size={target}\n'.encode(), check=True)


def grow():
    identity, current = identify()
    disk, root, total, _, _ = identity
    length = table(disk, total)
    target = total - ROOT
    blocks = filesystem(root)
    need(current in (INITIAL, length) and INITIAL//8 <= blocks <= current//8,
         'inconsistent kernel partition or filesystem size')

    def check(size):
        need(identify() == (identity, size), 'device or geometry changed')

    if length != target:
        need(blocks == INITIAL//8, 'unexpected initial filesystem size')
        check(current)
        print('Expanding SD root into all remaining unallocated space', flush=True)
        extend(disk, target)
        check(current)
        need(table(disk, total) == target, 'partition update failed')
    if current != target:
        check(current)
        subprocess.run(['/usr/bin/partx', '--update', '--nr', '2:2', disk], check=True)
    check(target)
    if blocks != target//8:
        subprocess.run(['/usr/sbin/resize2fs', root], check=True)
        os.sync()
    check(target)
    need(filesystem(root) == target//8, 'root growth incomplete')
    print('Verified SD root partition and ext4 size')


if __name__ == '__main__':
    try:
        grow()
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        sys.exit(f'Core62L SD growth stopped: {error}')
