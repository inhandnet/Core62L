#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Exercise the actual slot code and userspace in private scratch directories."""
import io, tarfile, runpy, subprocess as sp, tempfile, unittest, re
from pathlib import Path

R=Path(__file__).resolve().parents[1]
S=R/"filesystem/overlay/usr/lib/som-ota"
class Installer(unittest.TestCase):
    def test_boot_media(self):
        """Run startup_boot with simulated media. A successful boot never returns."""
        src = R / "board-support/ti-u-boot-2026.01+git/board/ti/am62lx/som-startup.c"
        code = r"""
#include <assert.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>

static int rom, present, card, emmc_failed, retry_card;
static int bsp_boot_device(void) { return rom; }
static bool bsp_sd_card_inserted(void) { putchar('D'); return present; }
static void udelay(int us) { putchar('!'); exit(0); }

static int boot_flasher(void)
{
    putchar('F');
    if (card == 1) {
        putchar('I');
        exit(0);
    }
    return card; /* zero for ordinary media, negative on rejection */
}

static int boot_medium(int dev, bool rescue)
{
    assert(!rescue || dev == 1);
    putchar(rescue ? 'R' : dev ? 'S' : 'E');
    if (dev || !emmc_failed)
        exit(0);
    card = retry_card;
    return -1;
}

#define printf(...) ((void)0)
#define puts(...) ((void)0)
"""
        source = src.read_text()
        start = source.index("int startup_boot(void)")
        code += source[start:source.index("\n}", start) + 2]
        code += r"""
int main(int argc, char **argv)
{
    assert(argc == 6);
    rom = atoi(argv[1]);
    present = atoi(argv[2]);
    card = atoi(argv[3]);
    emmc_failed = atoi(argv[4]);
    retry_card = atoi(argv[5]);
    startup_boot();
    return 1;
}
"""
        # D detect, F check flasher, I install, E eMMC, S SD, R rescue, ! halt.
        # Card status stands for the result of the separate FIT verification.
        cases = [
            ("empty slot",           (0, 0,  0, 0,  0), "DE"),
            ("valid on eMMC boot",   (0, 1,  1, 0,  0), "DFI"),
            ("ordinary SD",          (0, 1,  0, 0,  0), "DFE"),
            ("rejected on eMMC",     (0, 1, -1, 0,  0), "DFE"),
            ("SD installer",         (1, 1,  1, 0,  0), "FI"),
            ("rejected on SD",       (1, 1, -1, 0,  0), "F!"),
            ("SD system",            (1, 1,  0, 0,  0), "FS"),
            ("late installer",       (0, 0,  0, 1,  1), "DEFI"),
            ("signed rescue path",   (0, 1,  0, 1,  0), "DFEFR"),
            ("bad installer twice",  (0, 1, -1, 1, -1), "DFEF!"),
            ("unknown ROM device",  (-1, 1,  1, 0,  0), "!"),
        ]
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / "boot"
            sp.run(["cc", "-x", "c", "-o", exe, "-"], input=code, text=True, check=True)
            for name, args, expected in cases:
                with self.subTest(name=name):
                    events = sp.check_output([exe, *map(str, args)], text=True, timeout=3)
                    self.assertEqual(events, expected)

    def test_boot_intent(self):
        digest = runpy.run_path(str(R/"scripts/som-image.py"))["legacy_marker_digest"]
        self.assertEqual(digest(None), "")
        legacy = digest("prior")
        for invalid in ("", "som", "prior.flasher=1", "a b", "*", "a\n", "a"*33):
            with self.assertRaises(ValueError):
                digest(invalid)
        standard = "som.flasher=1"
        alternate = "prior.flasher=1"
        for approved in ("", legacy):
            for arg in (standard, alternate, "", "somXflasher=1", "som.flasher=10",
                        "extra.som.flasher=1", "other.flasher=1", "som.flasher=1x",
                        "som.flasher=0 "+standard, standard+" "+standard,
                        alternate+" "+standard, standard+" other.flasher=0",
                        "-- "+standard, "rauc.slot=A "+standard, "som.bootdev=mmc0 "+alternate):
                with self.subTest(arg=arg, approved=bool(approved)):
                    res = sp.run(["sh", R/"filesystem/flasher/check-boot", approved],
                                 input=f"console=ttyS0,115200n8 {arg}\n", text=True)
                    accept = arg == standard or (arg == alternate and approved == legacy)
                    self.assertEqual(res.returncode, 0 if accept else 1)


class SigningProfiles(unittest.TestCase):
    def test_default_ti_key_limits(self):
        with tempfile.TemporaryDirectory() as folder:
            d=Path(folder)
            env={"PATH":"/usr/bin:/bin","BASE":str(R/"README.md"),"OUT":str(d/"obj"),
                 "XDG_CACHE_HOME":str(d/"cache"),"VER":"V1.0.0"}
            for change in ({"VER":"V1.0.0-rc1"},{"FACTORY_RECORD":str(d/"missing")},
                           {"VER":"V1.0.0-dev2","FACTORY_RECORD":str(d/"missing")}):
                result=sp.run(["bash",R/"scripts/build-ab.sh"],env={**env,**change},
                              capture_output=True,text=True)
                self.assertEqual(result.returncode,2)
                self.assertIn("Set external KEYS",result.stderr)
                self.assertFalse((d/"cache").exists())

    def test_sdk_version_uses_ti_key(self):
        # A present but unusable default directory proves the version was accepted
        # and the TI profile selected, without generating keys.
        with tempfile.TemporaryDirectory() as folder:
            d=Path(folder)
            (d/"cache/core62l/ti-dev").mkdir(parents=True)
            for version in ("V1.0.0","V1.0.0-dev1"):
                result=sp.run(["bash",R/"scripts/build-ab.sh"],capture_output=True,text=True,
                              env={"PATH":"/usr/bin:/bin","BASE":str(R/"README.md"),"OUT":str(d/"obj"),
                                   "XDG_CACHE_HOME":str(d/"cache"),"VER":version})
                self.assertEqual(result.returncode,1)
                self.assertIn("Invalid default development directory",result.stderr)

    def test_ti_marker_cannot_enable_provisioning(self):
        sdk=runpy.run_path(str(R/"scripts/sdk-security.py"))
        with tempfile.TemporaryDirectory() as folder:
            d=Path(folder)
            profile=d/"TI-DEVELOPMENT"
            self.assertEqual(sdk["fit_name"](d),"som")
            profile.touch()
            self.assertEqual(sdk["fit_name"](d),"custMpk")
            with self.assertRaisesRegex(ValueError,"requires TEST-ONLY"):
                sdk["verify"](d)
            (d/"TEST-ONLY").touch()
            conf=d/"factory.toml"
            conf.write_text((R/"configs/security.toml").read_text().replace("enabled = false","enabled = true"))
            with self.assertRaisesRegex(ValueError,"cannot provision"):
                sdk["policy"](d,conf,d/"dest")
            self.assertFalse((d/"dest").exists())


class Local(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d=d=Path(tmp.name)
        (d/"env").write_text((R/"layout/bootctl-default.env").read_text())
        (d/"cmdline").write_text("rauc.slot=A som.bootdev=mmc0\n")
        (d/"mounts").write_text("dev /audit ext4 rw 0 0\ndev /userdata ext4 rw 0 0\n")
        (d/"run/som/layers/security/etc/som").mkdir(parents=True)
        (d/"run/som/lower/etc").mkdir(parents=True)
        (d/"audit").mkdir()
        (d/"run/som/lower/etc/som-release").write_text("SOM_VERSION=V1.1.0\n")
        (d/"run/som/layers/security/etc/som/ota.conf").write_text("OTA_ROLLBACK=current\nOTA_COMPATIBLE=Core62L\n")
        # Substitute only I/O edges. No block devices, host logging or actual provisioning.
        for name in ("backend","audit-boot","audit-log","lib.sh","mark-good","pre-install"):
            t=(S/name).read_text()
            for a,b in (("/usr/lib/som-ota/",str(d)+"/"),("/proc/cmdline",str(d/"cmdline")),
                        ("/sys/class/rtc/rtc0",str(d/"rtc0")),
                        ("/persist/.som-factory-reset",str(d/"reset-request")),
                        ("/proc/mounts",str(d/"mounts")),("/run/som",str(d/"run/som")),
                        ("=/audit/","="+str(d/"audit")+"/"),("chmod 0700 /audit",":"),
                        ("sync /audit",":"),("/var/lib/som-enroll/ready",str(d/"ready")),
                        ("exec /usr/sbin/efuse arm","exit 97")):
                t=t.replace(a,b)
            (d/name).write_text(t)
        for name,contents in {
            "fw_printenv":'grep "^$4=" "$AB_TMP/env" | cut -d= -f2-',
            "fw_setenv":'while IFS="=" read -r k v; do sed -i "s/^$k=.*/$k=$v/" "$AB_TMP/env"; done',
            "logger":"exit 0", "busybox":"exit 1", "chattr":"exit 0", "sync":"exit 0",
            "dmsetup":"echo '0 123 verity V'",
            "rauc":'test "$*" = "status mark-good" && exec sh "$AB_TMP/backend" set-state B good',
        }.items():
            f=d/name
            f.write_text("#!/bin/sh\nset -eu\n"+contents+"\n")
            f.chmod(0o700)
    def invoke(self,name,*args,rc=0,extra=None):
        result=sp.run(["/bin/sh", self.d/name,*args],capture_output=True,text=True,
                      env={"PATH":str(self.d)+":/usr/bin:/bin","AB_TMP":str(self.d),
                           "RAUC_BUNDLE_MOUNT_POINT":str(self.d), **(extra or {})})
        self.assertEqual(result.returncode,rc,result.stderr+result.stdout)
        return result.stdout.strip()
    def test_slot_trial_and_confirmation(self):
        self.assertEqual(self.invoke("backend","get-primary"),"A")
        self.invoke("backend","set-state","A","bad",rc=1)
        self.invoke("backend","set-primary","B")
        self.assertEqual(self.invoke("backend","get-primary"),"B")
        self.assertIn("BOOT_B_SUCCESSFUL=0",(self.d/"env").read_text())
        (self.d/"cmdline").write_text("rauc.slot=B som.bootdev=mmc0\n")
        self.invoke("audit-boot")
        self.invoke("mark-good",rc=1)
        self.assertIn("BOOT_B_SUCCESSFUL=0",(self.d/"env").read_text())
        (self.d/"ready").touch()
        self.invoke("mark-good")
        self.assertIn("BOOT_B_SUCCESSFUL=1",(self.d/"env").read_text())
        self.assertIn("ota-confirm",(self.d/"audit/som.log").read_text())
        self.assertFalse((self.d/"audit/.ota-pending").exists())
        self.invoke("backend","set-primary","C",rc=2)
    def test_audit_time_source(self):
        rtc = self.d/"rtc0"
        rtc.mkdir()
        release = self.d/"run/som/lower/etc/som-release"
        release.write_text(release.read_text()+"SOM_BUILD_TIME=2026-01-01T00:00:00Z\n")
        for initialized, value, clock in (
                ("0", "1767225600", "unset"), ("1", "", "unset"),
                ("1", "invalid", "unset"), ("1", "1767225599", "unset"),
                ("1", "1767225600", "rtc")):
            (rtc/"hctosys").write_text(initialized)
            (rtc/"since_epoch").write_text(value)
            self.invoke("audit-boot")
            self.assertIn("clock="+clock, (self.d/"audit/som.log").read_text().splitlines()[-1])
        (self.d/"busybox").write_text("#!/bin/sh\necho 'status: 0'\n")
        self.invoke("audit-log", "synced")
        self.assertIn("clock=ntp", (self.d/"audit/som.log").read_text().splitlines()[-1])
    def test_rollback_audit(self):
        self.invoke("backend","set-primary","B")
        self.invoke("backend","set-state","B","bad")
        self.invoke("audit-boot")
        self.assertIn("ota-rollback from=B to=A",(self.d/"audit/som.log").read_text())
    def test_reset_excludes_install_and_records_outcome(self):
        (self.d/"manifest.raucm").write_text("[update]\ncompatible=Core62L\nversion=V1.1.1\n")
        (self.d/"reset-request").touch()
        self.invoke("pre-install",rc=1)
        self.assertIn("ota-reject reason=factory-reset",(self.d/"audit/som.log").read_text())
        (self.d/"reset-request").unlink()
        for result in ("done","failed"):
            (self.d/"run/som/factory-reset").write_text(result+"\n")
            self.invoke("audit-boot")
            self.assertIn("factory-reset result="+result,(self.d/"audit/som.log").read_text())
    def test_fit_transition_refused_before_mount(self):
        (self.d/"manifest.raucm").write_text("[update]\ncompatible=Core62L\nversion=V1.1.1\n")
        (self.d/"run/som/layers/security/etc/som/fit.sha256").write_text("a"*64+"\n")
        with tarfile.open(self.d/"loader.tar","w") as archive:
            for name,data in (("FIT_SHA256",b"b"*64+b"\n"),("LOADER_VERSION",b"1.2.0\n"),("tiboot3.bin",b"test")):
                member=tarfile.TarInfo(name)
                member.size=len(data)
                archive.addfile(member,io.BytesIO(data))
        # No actual block device, mount or system logger is available to the test.
        for tool in ("mount","umount"):
            f=self.d/tool
            f.write_text("#!/bin/sh\nexit 96\n")
            f.chmod(0o700)
        self.invoke("pre-install",rc=1,extra={"RAUC_TARGET_SLOTS":"1",
                    "RAUC_IMAGE_CLASS_1":"loader","RAUC_IMAGE_NAME_1":"loader.tar"})
        self.assertIn("ota-reject reason=fit-trust",(self.d/"audit/som.log").read_text())
    def test_policy(self):
        for product,version,rc in (("Core62L","V1.1.1",0),("Other","V1.1.1",1),
                                   ("Core62L","V1.0.9",1),("Core62L","invalid",1)):
            (self.d/"manifest.raucm").write_text(f"[update]\ncompatible={product}\nversion={version}\n")
            self.invoke("pre-install",rc=rc)
        log=(self.d/"audit/som.log").read_text()
        for reason in ("version","compatible","rollback"):
            self.assertIn("ota-reject reason="+reason, log)
    def test_audit_rotation_and_redaction(self):
        f=self.d/"audit/som.log"
        self.invoke("audit-log","boot")
        self.assertEqual(f.stat().st_mode & 0o777,0o600)
        self.invoke("audit-log","second")
        self.assertEqual(len(f.read_text().splitlines()),2)
        self.assertTrue(f.read_bytes().endswith(b"\n"))
        f.write_bytes(b"a"*1048576)
        self.invoke("audit-log","next")
        self.assertEqual(f.with_suffix(".log.1").stat().st_size,1048576)
        self.assertIn("next",f.read_text())
        event=runpy.run_path(str(S/"audit-access"))["event"]
        self.assertEqual(event("sshd-session","Failed password for example from 192.0.2.1 port 22 ssh2")[0],"login-failed")
        e=event("sudo","tester : TTY=pts/0 ; PWD=/ ; USER=root ; COMMAND=/bin/echo hidden-test-argument")
        self.assertEqual(e[0],"sudo")
        self.assertNotIn("hidden-test-argument",str(e))
    def test_pending_factory_request_must_follow_active_slot(self):
        # If B fails before Linux starts and A boots instead, A must never
        # arm the pending factory request installed with B.
        self.invoke("backend","set-primary","B")
        state=self.d/"env"
        state.write_text(state.read_text().replace("EFUSE_REQ=0","EFUSE_REQ=2"))
        (self.d/"ready").touch()
        self.invoke("mark-good",rc=1)
        self.assertIn("EFUSE_REQ=2",state.read_text())
        self.invoke("backend","set-state","B","bad")
        self.invoke("audit-boot")
        self.assertIn("EFUSE_REQ=0",state.read_text())
    def test_uboot_slot_engine(self):
        c=(R/"board-support/ti-u-boot-2026.01+git/board/ti/am62lx/som-startup.c").read_text()
        code="""#include <stdbool.h>
#include <stdio.h>
#include <assert.h>
#include <setjmp.h>
#define ARRAY_SIZE(x) (sizeof(x)/sizeof(*x))
typedef unsigned u32;
struct blk_desc {};
static jmp_buf jump;
static int selected,writes,error,boot_mmcdev;
static int try_slot(struct blk_desc *d,char s,bool ro) {selected=s; longjmp(jump,1);}
static int save_bootctl(void) {writes++; return error;}
"""
        code+=re.search(r"#define BOOT_TRIES\s+\d+",c)[0]+"\n"
        code+=c[c.index("struct slot_state {"):c.index("static int slot_value")]
        code+=c[c.index("enum slot_action {"):c.index("/* bootctl unreadable")]
        code+="""
static int boot(void) {
    if (setjmp(jump)==0) { boot_slots(NULL); return -1; }
    return selected;
}
int main(void) {
    bootctl.slot[0]=(struct slot_state){true,true,0};
    assert(boot()=='A' && !writes);
    bootctl.active=1; bootctl.slot[1]=(struct slot_state){true,false,0};
    error=1; assert(boot()=='A' && !bootctl.slot[1].tries); error=0;
    for (int i=1;i<=3;i++) { assert(boot()=='B'); assert(bootctl.slot[1].tries==i); }
    assert(boot()=='A' && !bootctl.slot[1].bootable && bootctl.active==0);
    bootctl.active=1; bootctl.slot[1]=(struct slot_state){true,true,0};
    writes=0; assert(boot()=='B' && !writes);
    return 0;
}
"""
        sp.run(["cc","-x","c","-o",self.d/"slots","-"],input=code,text=True,check=True)
        sp.run([self.d/"slots"],check=True,stdout=sp.DEVNULL)
if __name__=="__main__":
    unittest.main(verbosity=2)
