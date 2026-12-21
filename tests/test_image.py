# SPDX-License-Identifier: Apache-2.0
"""Use temporary files, never mount images or download real inputs."""
import hashlib
import io
import json
from pathlib import Path
import subprocess
import struct
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import build_image as image
import ci_image as ci


class ImageInputs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.data = b"synthetic input"
        self.cfg = json.loads(ci.LOCK.read_bytes())
        self.cfg.update(bytes=len(self.data), sha256=hashlib.sha256(self.data).hexdigest())

    def test_image_file_limits(self):
        for name, limit in [('etc/config', 64 * image.MIB), ('usr/sbin/dockerd', 80 * image.MIB)]:
            for size in (0, 23, limit):
                inode = bytearray(128)
                struct.pack_into('<I', inode, 4, size)
                self.assertEqual(image.verify_file_size(name, inode, size), size)
            struct.pack_into('<I', inode, 4, limit+1)
            with self.assertRaisesRegex(ValueError, 'file length'):
                image.verify_file_size(name, inode, limit+1)

    def test_image_inode_length_mismatch(self):
        inode = bytearray(128)
        struct.pack_into('<I', inode, 4, 69103720)
        self.assertEqual(image.verify_file_size('usr/sbin/dockerd', inode, 69103720), 69103720)
        with self.assertRaisesRegex(ValueError, 'file length'):
            image.verify_file_size('usr/sbin/dockerd', inode, 69103719)
        struct.pack_into('<I', inode, 108, 1)
        with self.assertRaisesRegex(ValueError, 'file length'):
            image.verify_file_size('usr/sbin/dockerd', inode, 69103720)

    def test_large_contiguous_extent(self):
        fs = object.__new__(image.w8.Ext4)
        fs.bs = 4096
        blocks = 16385
        size = fs.bs * blocks
        node = bytearray(128)
        struct.pack_into('<I', node, 4, size)
        struct.pack_into('<I', node, 32, 0x80000)
        struct.pack_into('<HHHHI', node, 40, 0xf30a, 1, 4, 0, 0)
        struct.pack_into('<IHHI', node, 52, 0, blocks, 0, 2)
        with tempfile.TemporaryFile() as stream:
            stream.truncate(size + 2 * fs.bs)
            stream.seek(2 * fs.bs)
            stream.write(b'first')
            stream.seek(-4, 2)
            stream.write(b'last')
            stream.flush()
            fs.get = mock.Mock(wraps=image.w8.region(stream, 0, stream.tell()))
            data = fs.content(node, size)
            self.assertEqual((len(data), data[:5], data[-4:]), (size, b'first', b'last'))
            self.assertTrue(all(c.args[1] <= 4 * image.MIB for c in fs.get.call_args_list))
            with self.assertRaisesRegex(ValueError, 'range outside partition'):
                fs.get(0, size)
            with self.assertRaisesRegex(ValueError, 'range outside partition'):
                fs.get(stream.tell(), 1)

    def test_download(self):
        def fake(cmd, stdout, check):
            self.assertTrue(check)
            self.assertEqual(cmd[0:2], ["curl", "-q"])
            self.assertEqual(cmd[-1], ci.RELEASES + "/" + self.cfg["input_tag"] + "/" + self.cfg["file"])
            self.assertEqual(cmd.count("=https"), 2)
            stdout.write(self.data)
        with mock.patch.object(ci.subprocess, "run", fake):
            self.assertEqual(ci.fetch(self.cfg, self.root).read_bytes(), self.data)
            with self.assertRaises(FileExistsError):
                ci.fetch(self.cfg, self.root)

    def test_tampered_download(self):
        for data in (self.data[::-1], self.data[:-1]):
            with self.subTest(data=data), tempfile.TemporaryDirectory() as tmp:
                def fake(cmd, stdout, check):
                    stdout.write(data)
                with mock.patch.object(ci.subprocess, "run", fake), self.assertRaisesRegex(ValueError, "digest"):
                    ci.fetch(self.cfg, Path(tmp))

    def test_input_scope(self):
        for name, value in (("input_tag", "V1.0.0"), ("input_tag", "../other"),
                            ("snapshot_utc", "latest"), ("file", "../file"),
                            ("bytes", True), ("sha256", "bad")):
            with self.subTest(name=name), mock.patch.object(ci.subprocess, "run") as run:
                with self.assertRaisesRegex(ValueError, "invalid Debian"):
                    ci.fetch(dict(self.cfg, **{name: value}), self.root)
                run.assert_not_called()

    def test_existing_output_precedes_network(self):
        with mock.patch.object(sys, "argv", ["ci_image", "--components", str(self.root),
                    "--output", str(self.root), "--download"]), mock.patch.object(ci, "fetch") as fetch:
            with mock.patch.object(sys, "stderr", io.StringIO()), self.assertRaises(SystemExit):
                ci.main()
            fetch.assert_not_called()

    def test_unlocked_archive(self):
        file = self.root / self.cfg["file"]
        file.write_bytes(self.data)
        with self.assertRaisesRegex(ValueError, "rootfs digest"):
            image.read_input(file, io.BytesIO())
        with self.assertRaisesRegex(ValueError, "input filename"):
            image.read_input(self.root / "other", io.BytesIO())

    def test_tar_escape(self):
        for bad in ("/absolute", "../escape", "link/path"):
            buf = io.BytesIO()
            with tarfile.open(fileobj=buf, mode="w") as tar:
                for name, kind in ((".", tarfile.DIRTYPE), ("link", tarfile.SYMTYPE), (bad, tarfile.REGTYPE)):
                    entry = tarfile.TarInfo(name)
                    entry.type = kind
                    if kind == tarfile.SYMTYPE:
                        entry.linkname = ".."
                    tar.addfile(entry)
            buf.seek(0)
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "invalid path|linked parent"):
                image.unpack(buf, self.root)
            self.assertFalse(list(self.root.iterdir()))

    def kernel(self, obj="drivers/example.o"):
        folder = self.root / "linux"
        rows = []
        for name in [".config", "include/config/kernel.release", "modules.builtin",
                     "modules.builtin.modinfo", "modules.order", "drivers/example.ko"]:
            path = folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(obj + "\n" if name == "modules.order" else "data")
            rows.append(image.digest(path) + "  linux/" + name + "\n")
        (self.root / "components.sha256").write_text("".join(rows))

    def test_modules(self):
        self.kernel()
        self.assertEqual(set(image.kernel_inputs(self.root)), {
            "modules.builtin", "modules.builtin.modinfo", "kernel/drivers/example.ko"})
        for name in ("drivers/example.ko", "modules.order", "modules.builtin",
                     "modules.builtin.modinfo", ".config", "include/config/kernel.release"):
            self.kernel()
            (self.root / "linux" / name).write_text("changed")
            with self.subTest(file=name), self.assertRaisesRegex(ValueError, "kernel input digest"):
                image.kernel_inputs(self.root)

    def test_missing_module_digest(self):
        self.kernel()
        p = self.root / "components.sha256"
        p.write_text("".join(p.read_text().splitlines(keepends=True)[:-1]))
        with self.assertRaisesRegex(ValueError, "kernel input digest"):
            image.kernel_inputs(self.root)

    def test_bad_module_path(self):
        for obj in ("/other.o", "../other.o", "a/./b.o", "a//b.o", "other.ko"):
            self.kernel(obj)
            with self.subTest(obj=obj), self.assertRaises(ValueError):
                image.kernel_inputs(self.root)

    def test_ti_make_spaces(self):
        out = self.root / "test path"
        result = subprocess.run(["bash", ci.HERE/"build-bsp.sh"], capture_output=True,
                                env={"PATH": "/usr/bin:/bin", "CROSS_COMPILE": "test-", "OUT": str(out)})
        self.assertEqual(result.returncode, 2)
        self.assertIn(b"whitespace", result.stderr)
        self.assertFalse(out.exists())
