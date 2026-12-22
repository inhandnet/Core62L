#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Check a compiled Core62L Linux DTB with fdtget, without booting a board."""

import argparse
from pathlib import Path
import subprocess
import sys


def require(actual, expected, field):
    if actual != expected:
        raise ValueError(f"{field}: expected {expected!r}, got {actual!r}")


def check(tree, soc, installer=False):
    def read(*args):
        result = subprocess.run(["fdtget", *args], text=True, capture_output=True)
        if result.returncode:
            raise ValueError(f"fdtget {' '.join(args)}: {result.stderr.strip()}")
        return result.stdout.strip()

    def string(node, key):
        return read("-t", "s", tree, node, key)

    def cells(node, key):
        return [int(v) for v in read("-t", "u", tree, node, key).split()]

    def expect(node, key, value):
        getter = string if isinstance(value, str) else cells
        require(getter(node, key), value, f"{node} {key}")

    def alias(name, node):
        expect("/aliases", name, node)
        expect(node, "status", "okay")

    def enabled(node):
        status = read("-d", "okay", "-t", "s", tree, node, "status")
        require(status, "okay", node + " status")

    memory = [n for n in read("-l", tree, "/").split() if n.startswith("memory@") or n == "memory"]
    require(memory, ["memory@80000000"], "RAM nodes")
    enabled("/memory@80000000")
    if installer:
        expect("/", "model", "InHand Core62L (core only)")
        expect("/", "compatible", "inhand,core62l ti,am62l3")
        require(sorted(read("-p", tree, "/aliases").split()), ["mmc0", "mmc1", "serial0"], "installer aliases")
    else:
        expect("/", "model", "InHand Core62L on Core62L-EVM")
        expect("/", "compatible", "inhand,core62l-evm inhand,core62l ti,am62l3")
    # RT disables CPU_IDLE, so no PSCI parent provider exists for the SCMI map.
    pds = "/firmware/scmi/protocol@11"
    enabled(pds)
    expect(pds, "#power-domain-cells", [1])
    require("power-domain-map" in read("-p", tree, pds).split(), False, "SCMI power-domain-map")
    expect("/timer-cl0-cpu0", "arm,no-tick-in-suspend", [])
    # The dual-core build exercises a template only. Its RAM size is a test input.
    expect("/memory@80000000", "device_type", "memory")
    expect("/memory@80000000", "reg", [0, 0x80000000, 0, 0x40000000])
    count = 1 if soc == "AM62L31" else 2
    cpus = sorted(n for n in read("-l", tree, "/cpus").split() if n.startswith("cpu@"))
    require(cpus, [f"cpu@{i}" for i in range(count)], "CPU nodes")
    cluster = "/cpus/cpu-map/cluster0"
    require(sorted(read("-l", tree, cluster).split()), [f"core{i}" for i in range(count)], "CPU map")
    for i, name in enumerate(cpus):
        node = "/cpus/" + name
        enabled(node)
        expect(node, "compatible", "arm,cortex-a53")
        expect(node, "reg", [i])
        expect(f"{cluster}/core{i}", "cpu", cells(node, "phandle"))

    bus = "/bus@f0000"
    uart = bus + "/serial@2800000"
    alias("serial0", uart)
    expect("/chosen", "stdout-path", uart)
    hosts = [("fa10000", 8), ("fa00000", 4)]
    if not installer:
        hosts.append(("fa20000", 4))
    for i, (address, width) in enumerate(hosts):
        mmc = f"{bus}/mmc@{address}"
        alias(f"mmc{i}", mmc)
        expect(mmc, "bus-width", [width])
        expect(mmc, "no-1-8-v" if i == 1 else "non-removable", [])
        if i == 1:
            expect(mmc, "max-frequency", [50000000])

    wd = "/watchdog-sgm820b"
    enabled(wd)
    expect(wd, "compatible", "linux,wdt-gpio")
    expect(wd, "gpios", cells(bus + "/gpio@600000", "phandle") + [1, 0])
    expect(wd, "hw_algo", "toggle")
    expect(wd, "hw_margin_ms", [30000])
    pmic_bus = bus + "/bus@a80000/i2c@2b200000"
    expect(pmic_bus, "status", "okay")
    enabled(pmic_bus + "/pmic@30")
    expect(pmic_bus + "/pmic@30", "compatible", "ti,tps65214")
    expect(bus + "/watchdog@e000000", "status", "disabled")
    for name in ("dwc3-usb@f900000", "dwc3-usb@f910000", "mmc@fa20000", "dss@30200000",
                 "dsi@30500000", "ethernet@8000000", "i2c@20000000"):
        expect(f"{bus}/{name}", "status", "disabled" if installer else "okay")
    if installer:
        print(f"PASS: Core62L {soc} SDFLASH, core only, UART, SD, eMMC, watchdog and PMIC")
        return
    expect("/aliases", "rtc0", bus + "/i2c@20000000/rtc@51")
    expect(bus + "/i2c@20000000/rtc@51", "compatible", "nxp,pcf8563")
    touch = bus + "/i2c@20010000/touchscreen@38"
    expect(touch, "compatible", "edt,edt-ft5406")
    expect(touch, "inhand,optional-touchscreen", [])
    cpsw = bus + "/ethernet@8000000"
    expect(cpsw, "status", "okay")
    expect(cpsw + "/mdio@f00", "status", "okay")
    for i, addr in enumerate([4, 7]):
        port = f"{cpsw}/ethernet-ports/port@{i + 1}"
        phy = f"{cpsw}/mdio@f00/ethernet-phy@{addr}"
        alias(f"ethernet{i}", port)
        expect(port, "phy-mode", "rmii")
        expect(port, "phy-handle", cells(phy, "phandle"))
        enabled(phy)
        expect(phy, "reg", [addr])
        expect(phy, "max-speed", [100])
    scope = " (compile-only template, hardware unverified)" if count == 2 else ""
    print(f"PASS: Core62L-EVM {soc}{scope}, {count} CPU(s), 1 GiB DT layout, UART, MMC, PMIC, watchdog, RMII")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dtb", type=Path)
    parser.add_argument("soc", choices=("AM62L31", "AM62L32"))
    parser.add_argument("--installer", action="store_true", help="check the core-only SDFLASH DTB")
    args = parser.parse_args()
    try:
        check(str(args.dtb.resolve(strict=True)), args.soc, args.installer)
    except (OSError, ValueError, RuntimeError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        sys.exit(1)
