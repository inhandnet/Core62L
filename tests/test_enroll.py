# SPDX-License-Identifier: Apache-2.0
"""Exercise enrollment with data files and doubles only, never host accounts."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1] / "scripts"))
from build_image import target_links


ROOT = Path(__file__).resolve().parents[1] / "rootfs" / "enroll"
SCRIPT = ROOT / "usr/local/sbin/som-enroll"
UNITS = ROOT / "etc/systemd/system"


class Enrollment(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.config = self.work / "sysconfig.txt"

    def shell(self, code, data="", success=True):
        # No host credentials or site-specific startup files.
        guard = """
set -eu -o pipefail
source "$1"
chpasswd() { exit 88; }
useradd() { exit 88; }
getent() { exit 88; }
ssh-keygen() { exit 88; }
systemctl() { exit 88; }
sync() { exit 88; }
"""
        result = subprocess.run(
            ["bash", "--noprofile", "--norc", "-c", guard + code, "test", str(SCRIPT)],
            cwd=self.work, env={"LC_ALL": "C", "PATH": "/usr/bin:/bin"},
            input=data, text=True, capture_output=True, timeout=5,
        )
        self.assertNotEqual(result.returncode, 88)
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertEqual(result.returncode, 1, result.stderr)
        return result.stdout

    def parse(self, data=None, success=True):
        if data is not None:
            self.config.write_bytes(data)
        return self.shell(
            """read_settings sysconfig.txt
printf '%s|%s|%s' "$user" "$password" "$public_key"
""", success=success)

    def test_missing_and_blank(self):
        self.assertEqual(self.parse(), "debian||")
        self.assertEqual(self.parse(b""), "debian||")
        self.assertEqual(self.parse(b"# settings\n \t\nuser_name=\n"), "debian||")

    def test_three_keys_and_crlf(self):
        self.assertEqual(
            self.parse(b" user_name = tester-2\r\nuser_password=a=b c\r\nuser_ssh_key=public\r\n"),
            "tester-2|a=b c|public",
        )

    def test_key_without_username(self):
        self.assertEqual(self.parse(b"user_ssh_key=one line"), "debian||one line")

    def test_values_are_data(self):
        self.assertEqual(self.parse(b"user_password=$(touch touched)#abc"), "debian|$(touch touched)#abc|")
        self.assertFalse((self.work / "touched").exists())

    def test_bad_lines(self):
        for row in (b"user_name=x\nuser_name=x", b"user_password=\n user_password=y",
                    b"user_ssh_key=a\nuser_ssh_key=b", b"network=auto", b"export user_name=x",
                    b"user_name", b"user_password=a\x00b", b"user_password=a\rb",
                    b"user_password=\x1bfoo", b"#" * 16385, b"user_ssh_key[x]=foo"):
            with self.subTest(row=row[:25]):
                self.parse(row, success=False)

    def test_invalid_names(self):
        for name in (b"root", b"-first", b"..", b"123", b"bad space", b"x" * 32, b"name:x"):
            with self.subTest(name=name):
                self.parse(b"user_name=" + name, success=False)

    def test_non_regular_config(self):
        self.config.symlink_to("missing")
        self.parse(success=False)
        self.config.unlink()
        self.config.mkdir()
        self.parse(success=False)

    def test_key_shape_and_decoder(self):
        self.shell("""
ssh-keygen() { [[ "$*" == '-lf -' ]] && grep -qx 'ssh-ed25519 dGVzdA=='; }
public_key='ssh-ed25519 dGVzdA== ignored comment'
check_key
[[ $public_key == 'ssh-ed25519 dGVzdA==' ]]
""")
        for line in ("ssh-ed25519 garbage", "command=x ssh-ed25519 blob", "https://invalid",
                     "ssh-ed25519 dGVzdA==\nssh-ed25519 dGVzdA=="):
            with self.subTest(line=line):
                self.shell("""
ssh-keygen() { grep -qx 'ssh-ed25519 dGVzdA=='; }
public_key=$(cat)
check_key
""", data=line, success=False)

    def test_password_policy_decides_about_the_first_login(self):
        code = """
user=debian password='%s'
chpasswd() {
    if [[ ${1-} == -c ]]; then cat; else grep -qx 'debian:Accepted-pass-1'; fi
}
chage() { printf 'EXPIRED %%s\\n' "$*"; }
set_password
[[ ! -v password ]]
printf 'temporary=%%s\\n' "$temporary"
"""
        self.assertEqual(self.shell(code % "Accepted-pass-1"), "temporary=0\n")
        # The initial password and a weak one open the first login only.
        for given, used in (("", "123456"), ("123456", "123456"), ("short", "short")):
            self.assertEqual(self.shell(code % given),
                             f"debian:{used}\nEXPIRED -d 0 debian\ntemporary=1\n")

    def test_no_password_without_forced_change(self):
        self.shell("""
user=debian password=
chpasswd() { [[ ${1-} == -c ]]; }
chage() { return 1; }
set_password
""", success=False)

    def test_mistakes_fall_back_to_the_defaults(self):
        (self.work / "ok").write_bytes((ROOT.parent / "sysconfig.txt").read_bytes())
        self.config.write_bytes((self.work / "ok").read_bytes())
        show = "load_settings sysconfig.txt\nprintf '%s|%s|%s|%s' \"$user\" \"$password\" \"$host\" \"$zone\"\n"
        # The file on the card is valid as it is, also after Notepad saved it.
        self.assertEqual(self.shell(show), "debian|123456||Etc/UTC")
        self.config.write_bytes(b"\xef\xbb\xbf" + (self.work / "ok").read_bytes().replace(b"\n", b"\r\n"))
        self.assertEqual(self.shell(show), "debian|123456||Etc/UTC")
        for bad in (b"user_name=root\n", b"unknown=1\n", b"hostname=Not_Valid\n", b"timezone=../../etc/shadow\n",
                    b"timezone=Mars/Base\n", b"user_password=a\nuser_password=b\n"):
            with self.subTest(bad=bad):
                self.config.write_bytes(bad)
                self.assertEqual(self.shell(show).splitlines()[-1], "debian|||")

    def test_existing_account(self):
        for passwd in ("system", "debian"):
            with self.subTest(name=passwd):
                self.shell("""
state=. user=%s
getent() { return 0; }
prepare_user
""" % passwd, success=False)
                self.assertFalse((self.work / "pending").exists())

    def test_user_groups(self):
        # Only groups present in the image are used. docker is never granted.
        result = self.shell("""
state=. user=core62l-test
save_state() { :; }
getent() {
    case "$1 $2" in
    "group dialout"|"group netdev"|"group gpio"|"group docker") return 0 ;;
    *) return 2 ;;
    esac
}
useradd() { printf 'GROUPS %s\\n' "$6"; exit 0; }
prepare_user
""")
        self.assertIn("GROUPS sudo,dialout,netdev,gpio\n", result)

    def test_other_pending_identity(self):
        (self.work / "pending").write_text("tester " + "a" * 36 + "\n")
        self.shell("state=. user=debian; prepare_user", success=False)
        self.shell("""
state=. user=tester
getent() { echo 'tester:x:1500:1500:Other:/home/tester:/bin/bash'; }
prepare_user
""", success=False)

    def test_boot_mount(self):
        for m in ("ext4 rw", "vfat ro,noexec", "vfat nosuid,rw,umask=0077"):
            with self.subTest(m=m):
                self.shell("""
findmnt() { echo '%s'; }
sync() { [[ $1 == -f && $2 == . ]]; }
check_boot_mount .
""" % m, success=m.startswith("vfat nosuid"))
        self.assertEqual(list(self.work.iterdir()), [])

    def test_state_write_and_sync_failure(self):
        self.shell("state=.; sync() { return 0; }; save_state pending token")
        self.assertEqual((self.work / "pending").read_text(), "token\n")
        self.shell("state=.; sync() { return 1; }; save_state configured test", success=False)

    def test_failed_final_sync_leaves_no_ready_marker(self):
        self.shell("state=.; sync() { [[ $2 != . ]]; }; save_state ready test", success=False)
        self.assertFalse((self.work / "ready").exists())

    def test_units(self):
        self.assertEqual(os.readlink(UNITS / "default.target"), "som-enroll.target")
        self.assertEqual(target_links()["etc/systemd/system/sshd-keygen.service"], "/dev/null")
        unit = (UNITS / "som-enroll.service").read_text()
        # The normal system starts after setup exits, without a restart.
        self.assertNotIn("reboot", SCRIPT.read_text())
        self.assertIn("OnSuccess=som-handover.service", unit.splitlines())
        self.assertNotIn("RemainAfterExit", unit)
        handover = (UNITS / "som-handover.service").read_text().splitlines()
        self.assertIn("ConditionPathExists=/var/lib/som-enroll/ready", handover)
        self.assertIn("ExecStart=/usr/bin/systemctl --no-block start multi-user.target", handover)
        self.assertIn("TTYPath=/dev/ttyS0", unit)
        for key in ("Requires=", "After="):
            line, = [v for v in unit.splitlines() if v.startswith(key)]
            self.assertIn("som-grow.service", line)
            self.assertIn("systemd-random-seed.service", line)
        for unit in ("getty@.service", "serial-getty@.service", "ssh.service", "ssh.socket",
                     "console-getty.service", "sshd@.service"):
            dropin = UNITS / (unit + ".d") / "10-som-enroll.conf"
            self.assertIn("ConditionPathExists=/var/lib/som-enroll/ready", dropin.read_text())

    def test_policy(self):
        for path, rules in [
            ("pam.d/common-password", ["minlen=12", "minclass=3", "maxrepeat=3", "enforce_for_root",
                                       "pam_pwquality.so", "use_authtok", "yescrypt"]),
            ("pam.d/common-auth", ["preauth", "authfail", "authsucc"]),
            ("security/faillock.conf", ["deny = 5", "fail_interval = 900", "unlock_time = 600"]),
            ("ssh/sshd_config.d/00-som.conf", ["MaxAuthTries 3", "PermitRootLogin no",
                                                 "PermitEmptyPasswords no", "UsePAM yes"]),
        ]:
            text = (ROOT / "etc" / path).read_text()
            for rule in rules:
                self.assertIn(rule, text)
        self.assertNotIn("nullok", (ROOT / "etc/pam.d/common-auth").read_text())


if __name__ == "__main__":
    unittest.main()
