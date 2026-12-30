# SPDX-License-Identifier: Apache-2.0
"""Exercise the real firmware branches with stubbed hardware, without a board."""
from pathlib import Path
import re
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
    def test_ab_loader_defaults_install_embedded_token(self):
        versions = []
        for name in ("build-ab.sh", "build-ab-uboot.sh"):
            script = (ROOT / "scripts" / name).read_text()
            matches = re.findall(r"\$\{LOADER_VERSION:-(\d+\.\d+\.\d+)\}", script)
            self.assertEqual(len(matches), 1, name)
            versions.append(tuple(map(int, matches[0].split("."))))
        self.assertEqual(versions[0], versions[1])
        # A same-key update skips the shared loader unless its version increases.
        self.assertGreater(versions[0], (1, 0, 0))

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

    def test_uart_statistics_resume_before_lock(self):
        path = BOARD / "ti-linux-kernel-6.18.38+git-ti-rt/drivers/tty/serial/serial_core.c"
        text = path.read_text()
        begin = text.index("	if (capable(CAP_SYS_ADMIN)) {\n", text.index("static void uart_line_info("))
        end = text.index('		seq_printf(m, " tx:%u rx:%u"', begin)
        run_c("""
#define CAP_SYS_ADMIN 0
#define capable(x) 1
#define UART_PM_STATE_ON 0
struct device { int refs, active; };
struct uart_port;
struct uart_ops { unsigned (*get_mctrl)(struct uart_port *); };
struct uart_port { struct device *dev; const struct uart_ops *ops; };
struct uart_state { int pm_state; };
static int locked, resumes;
/* The resume callback restores registers under the port lock. */
static int pm_runtime_get_sync(struct device *d) {
    assert(d);
    if (!d->refs++ && !d->active) { assert(!locked); d->active = 1; resumes++; }
    return 0;
}
static int pm_runtime_put(struct device *d) {
    assert(d && d->refs > 0 && !locked);
    if (!--d->refs) d->active = 0;
    return 0;
}
static struct uart_port *current_port;
static void uart_change_pm(struct uart_state *s, int state) {
    if (current_port->dev) {
        pm_runtime_get_sync(current_port->dev);
        pm_runtime_put(current_port->dev);
    }
    s->pm_state = state;
}
static unsigned get_mctrl(struct uart_port *p) {
    assert(locked);
    if (p->dev) { pm_runtime_get_sync(p->dev); p->dev->refs--; }
    return 5;
}
#define scoped_guard(kind, port) for (locked = 1; locked; locked = 0)
static unsigned check(struct uart_state *state, struct uart_port *uport) {
    unsigned status = 0;
    int pm_state;
    current_port = uport;
""" + text[begin:end] + """
    }
    return status;
}
int main(void) {
    static const struct uart_ops ops = { get_mctrl };
    struct device dev = {0};
    struct uart_port port = { &dev, &ops }, legacy = { 0, &ops };
    struct uart_state closed = { 3 }, open = { UART_PM_STATE_ON };
    assert(check(&closed, &port) == 5 && resumes == 1);
    assert(closed.pm_state == 3 && !dev.refs && !dev.active);
    assert(check(&open, &port) == 5 && resumes == 2 && !dev.refs);
    assert(check(&closed, &legacy) == 5 && resumes == 2);
}
""")

    def test_uart_service_policy(self):
        etc = ROOT / "filesystem/overlay/etc/systemd"
        units = etc / "system"
        unit = (units / "som-enroll.service").read_text()
        for line in ("Type=exec", "Restart=on-failure", "TTYPath=/dev/ttyS0",
                     "TTYRows=24", "TTYColumns=80", "PrivateMounts=yes"):
            self.assertIn(line, unit.splitlines())
        self.assertNotIn("udev-trigger", unit)
        self.assertIn("OnSuccess=som-handover.service", unit.splitlines())
        self.assertNotIn("RemainAfterExit", unit)
        self.assertNotIn("network.target", (units / "systemd-user-sessions.service").read_text())
        self.assertIn("Type=simple", (units / "serial-getty@ttyS0.service.d/20-som-console.conf").read_text())
        self.assertIn("LogLevel=notice", (etc / "system.conf.d/60-som-console.conf").read_text())
