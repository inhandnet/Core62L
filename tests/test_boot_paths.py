# SPDX-License-Identifier: Apache-2.0
"""Exercise the real firmware branches with stubbed hardware, without a board."""
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
BOARD = ROOT / "board-support"


def run_c(code):
    with tempfile.TemporaryDirectory() as tmp:
        exe = Path(tmp) / "check"
        subprocess.run(["cc", "-std=gnu11", "-Wall", "-Werror", "-x", "c", "-", "-o", exe],
                       input="#include <assert.h>\n#include <errno.h>\n" + code,
                       text=True, check=True)
        subprocess.run([exe], check=True)


class BootPaths(unittest.TestCase):
    def test_optional_scmi_message(self):
        path = BOARD / "ti-u-boot-2026.01+git/drivers/firmware/scmi/scmi_agent-uclass.c"
        text = path.read_text()
        begin = text.index("ret = scmi_base_protocol_message_attrs(dev, SCMI_BASE_DISCOVER_AGENT")
        end = text.index("ret = scmi_base_discover_list_protocols", begin)
        run_c("""
#define SCMI_BASE_DISCOVER_AGENT 7
#define dev_err(...) ((void)0)
static int queries, calls, result;
static int scmi_base_protocol_message_attrs(void *d, unsigned m, unsigned *a) {
    assert(m == 7);
    ++queries;
    return result;
}
static int scmi_base_discover_agent(void *d, unsigned arg, unsigned *id, char **name) {
    assert(arg == 0xffffffff && queries == 1);
    calls++;
    *id = 10;
    return 0;
}
static int check(void) {
    struct {unsigned agent_id; char *agent_name;} obj = {0}, *priv = &obj;
    int ret;
    void *dev = 0;
    unsigned attributes;
""" + text[begin:end] + """
    assert(priv->agent_id == (result ? 0xffffffff : 10));
    return 0;
}
int main(void) {
    result = -ENOENT;
    assert(!check() && queries == 1 && !calls);
    queries = 0; result = -EOPNOTSUPP;
    assert(!check() && queries == 1 && !calls);
    queries = 0; result = -ETIMEDOUT;
    assert(check() == -ETIMEDOUT && !calls);
    queries = 0; result = 0;
    assert(!check() && queries == 1 && calls == 1);
}
""")

    def test_optional_panel_initial_read(self):
        path = BOARD / "ti-linux-kernel-6.18.38+git-ti-rt/drivers/input/touchscreen/edt-ft5x06.c"
        text = path.read_text()
        begin = text.index("static int edt_ft5x06_read_id(")
        end = text.index("static int edt_ft5x06_ts_identify", begin)
        self.assertEqual(text.count("edt_ft5x06_read_id("), 2)
        run_c("""
typedef unsigned char u8;
struct device {};
struct regmap {};
#define EDT_NAME_LEN 23
#define dev_dbg(...) ((void)0)
#define msleep(ms) assert(ms == 20)
#define device_property_read_bool(dev, prop) optional
static int optional, calls, first, second;
static int regmap_bulk_read(struct regmap *m, int addr, u8 *buf, int len) {
    assert(addr == 0xbb && len == EDT_NAME_LEN-1);
    return calls++ ? second : first;
}
""" + text[begin:end] + """
static void check(int opt, int a, int b, int expect, int n) {
    calls = 0; optional = opt; first = a; second = b;
    assert(edt_ft5x06_read_id(0,0,0) == expect && calls == n);
}
int main(void) {
    check(1,0,0,0,1);
    check(1,-EREMOTEIO,0,0,2);
    check(1,-EREMOTEIO,-EREMOTEIO,-ENODEV,2);
    check(1,-ENXIO,-ENXIO,-ENODEV,2);
    check(1,-ETIMEDOUT,0,-ETIMEDOUT,1);
    check(1,-ENXIO,-EIO,-EIO,2);
    check(0,-EREMOTEIO,0,-EREMOTEIO,1);
}
""")

    def test_uart_service_policy(self):
        etc = ROOT / "filesystem/overlay/etc/systemd"
        units = etc / "system"
        unit = (units / "core62l-enroll.service").read_text()
        for line in ("Type=exec", "Restart=on-failure", "TTYPath=/dev/ttyS0",
                     "TTYRows=24", "TTYColumns=80", "PrivateMounts=yes"):
            self.assertIn(line, unit.splitlines())
        self.assertNotIn("udev-trigger", unit)
        self.assertNotIn("network.target", (units / "systemd-user-sessions.service").read_text())
        self.assertIn("Type=simple", (units / "serial-getty@ttyS0.service.d/20-core62l-console.conf").read_text())
        self.assertIn("LogLevel=notice", (etc / "system.conf.d/60-core62l-console.conf").read_text())
