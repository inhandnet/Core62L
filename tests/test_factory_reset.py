# SPDX-License-Identifier: Apache-2.0
"""Exercise the reset request and initramfs decision with no real disks or reboot."""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
USR = ROOT / "filesystem/overlay/usr"
UUID = "cbeb2570-a037-4410-b8c4-963dba088546"
DISK = "/dev/mmcblk0p8"
REQUEST = f"A {DISK} {UUID}\n"


class FactoryReset(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.d = d = Path(temp.name)
        for name in ("persist", "audit", "run/som"):
            (d / name).mkdir(parents=True)
        self.request = d / "persist/.som-factory-reset"
        (d / "ready").touch()
        (d / "cmdline").write_text("rauc.slot=A som.bootdev=mmc0\n")
        # Exercise the real parser and slot checks. Replace all hardware I/O.
        lib = (USR / "lib/som-ota/lib.sh").read_text().replace("/proc/cmdline", str(d / "cmdline"))
        (d / "lib.sh").write_text(lib + r'''
OTA_PENDING="$D/audit/.ota-pending"
audit_log() { echo "$*" >> "$D/log"; }
env_get() {
    case "$1" in
        BOOT_ACTIVE) echo "$ACTIVE" ;;
        EFUSE_REQ) echo "$LOCK_REQ" ;;
        BOOT_*_SUCCESSFUL) echo "$CONFIRMED" ;;
        BOOT_*_BOOTABLE) echo 1 ;;
    esac
}
part() {
    case "$1" in
        persist) echo /dev/mmcblk0p7 ;;
        audit) echo /dev/mmcblk0p6 ;;
        userdata) echo "$DATA" ;;
    esac
}
id() { echo "$UID_STUB"; }
findmnt() { echo "$(part "${3#/}") $FSTYPE"; }
blkid() {
    case "$3" in
        TYPE) echo "$FSTYPE" ;;
        UUID) echo "$ID" ;;
        *) return 1 ;;
    esac
}
busctl() {
    if [ -e "$D/persist/.som-factory-reset" ]; then
        printf 's "%s"\n' "$OP_AFTER"
    else
        printf 's "%s"\n' "$OP"
    fi
}
sync() { echo "sync $*" >> "$D/log"; return "$SYNC_RC"; }
systemctl() { echo "systemctl $*" >> "$D/log"; return "$REBOOT_RC"; }
''')
        for tool in ("somctl", "factory-reset"):
            src = USR / "sbin" / tool
            self.assertTrue(os.access(src, os.X_OK))
            body = src.read_text().replace("/usr/lib/som-ota/lib.sh", str(d / "lib.sh"))
            body = body.replace("/usr/sbin/factory-reset", str(d / "factory-reset"))
            body = body.replace("/var/lib/som-enroll/ready", str(d / "ready"))
            body = body.replace("/run/som", str(d / "run/som")).replace("/persist", str(d / "persist"))
            (d / tool).write_text(body)
            (d / tool).chmod(0o700)

        init = (ROOT / "filesystem/initramfs/init").read_text()
        check = init[init.index("reset_userdata()"):init.index("\nRESET_RESULT=\n")]
        check = check.replace("/mnt/persist", str(d / "persist")).replace("/mnt/audit", str(d / "audit"))
        check = check.replace("0:0:600:1:54", f"{os.getuid()}:{os.getgid()}:600:1:54")
        (d / "boot").write_text(r'''
. "$D/lib.sh"
fw() { env_get "$2"; }
format_stub() {
    [ ! -e "$D/persist/.som-factory-reset" ] || exit 90
    echo "format $*" >> "$D/log"
    return "$FORMAT_RC"
}
FW_PRINTENV=fw BLKID=blkid MKE2FS=format_stub RESET_RESULT=
''' + check + '\nreset_userdata\necho "$RESET_RESULT"\n')
        self.assertLess(init.index("\nreset_userdata ||"), init.index("\nif ! prepare userdata "))
        self.assertLess(init.index("\nprepare persist "), init.index("\nreset_userdata ||"))

    def invoke(self, *args, reply="y\n", rc=0, boot=False, **env):
        opts = dict(D=str(self.d), DATA=DISK, ID=UUID, FSTYPE="ext4", OP="idle", OP_AFTER="idle", UID_STUB="0",
                    REBOOT_RC="0", SYNC_RC="0", FORMAT_RC="0", SLOT="A", ACTIVE="A", CONFIRMED="1",
                    DEV="mmcblk0", FALLBACK="0", DEGRADED="", LOCK_REQ="0")
        cmd = ["/bin/sh", self.d / "boot"] if boot else [self.d / "somctl", "factory-reset", *args]
        result = subprocess.run(cmd, input=reply, capture_output=True, text=True, env={**opts, **env})
        self.assertEqual(result.returncode, rc, result.stderr + result.stdout)
        return result.stdout.strip()

    def log(self):
        f = self.d / "log"
        return f.read_text() if f.exists() else ""

    def test_help_permissions_and_cancellation(self):
        self.assertEqual(self.invoke("--help"), "usage: sudo somctl factory-reset")
        self.invoke("-y", rc=2)
        self.invoke(UID_STUB="1000", rc=1)
        for reply in ("", "\n", "no\n", "not sure\n"):
            self.assertIn("Aborted.", self.invoke(reply=reply, rc=1))
        self.assertFalse(self.request.exists())
        self.assertEqual(self.log(), "")

    def test_requires_healthy_idle_system(self):
        for env in (dict(CONFIRMED="0"), dict(ACTIVE="B"), dict(LOCK_REQ="1"),
                    dict(DATA="/dev/mmcblk1p8"), dict(FSTYPE="tmpfs"), dict(OP="installing"),
                    dict(OP_AFTER="installing"), dict(ID=""), dict(REBOOT_RC="1"), dict(SYNC_RC="1")):
            with self.subTest(env=env):
                self.invoke(rc=1, **env)
                self.assertFalse(self.request.exists())
        for line in ("rauc.slot=A som.bootdev=mmc1", "rauc.slot=A som.bootdev=mmc0 som.bootctl=fallback"):
            (self.d / "cmdline").write_text(line + "\n")
            self.invoke(rc=1)
        self.assertEqual(self.log().count("systemctl reboot"), 1)

    def test_success_is_one_shot(self):
        self.assertIn("Factory reset requested.", self.invoke())
        self.assertEqual(self.request.read_text(), REQUEST)
        self.assertIn("factory-reset-request slot=A\nsystemctl reboot", self.log())
        self.invoke(rc=1)  # no replacement
        self.assertEqual(self.invoke(boot=True), "done")
        self.assertEqual(self.invoke(boot=True), "")
        self.assertEqual(self.log().count("format "), 1)
        self.assertTrue(self.log().endswith(f"sync -f {self.d}/persist\nformat -t ext4 -q -F -E nodiscard -L userdata {DISK}\n"))

    def test_wrong_partition_or_boot_state_cancels_request(self):
        for env in (dict(DEV="mmcblk1"), dict(FALLBACK="1"), dict(CONFIRMED="0"), dict(SLOT="B", ACTIVE="B"),
                    dict(DEGRADED="audit"), dict(ID="f" * 36), dict(FSTYPE="vfat"),
                    dict(DATA="/dev/mmcblk0p7"), dict(SYNC_RC="1")):
            with self.subTest(env=env):
                self.invoke()
                self.assertEqual(self.invoke(boot=True, **env), "failed")
                self.assertEqual(self.invoke(boot=True), "")
        self.assertNotIn("format ", self.log())

    def test_damaged_request_never_formats(self):
        for content in (REQUEST.rstrip(), REQUEST + "x", REQUEST.upper(), REQUEST.replace("p8", "p6")):
            self.request.write_text(content)
            self.request.chmod(0o600)
            self.assertEqual(self.invoke(boot=True), "failed")
        self.request.symlink_to(self.d / "ready")
        self.assertEqual(self.invoke(boot=True), "failed")
        self.assertTrue((self.d / "ready").exists())
        self.assertNotIn("format ", self.log())

    def test_format_failure_is_not_retried(self):
        self.invoke()
        self.assertEqual(self.invoke(boot=True, FORMAT_RC="1"), "failed")
        self.assertEqual(self.invoke(boot=True), "")
        self.assertEqual(self.log().count("format "), 1)


if __name__ == "__main__":
    unittest.main()
