# SPDX-License-Identifier: Apache-2.0
"""Verify Core62L control trees, binaries and environment without executing target code."""
from pathlib import Path
import hashlib
import json
import subprocess
import sys

if not __debug__:
    raise SystemExit("Assertions must be enabled")
out = Path(sys.argv[1])
cores = {'AM62L31':1, 'AM62L32':2}[sys.argv[2]]
cfg = dict(line.split('=',1) for line in (out/'.config').read_text().splitlines() if line.startswith('CONFIG_'))
def opt(name):
    return cfg.get('CONFIG_'+name, 'n')
for key in ('ARM64 NO_NET OF_UPSTREAM SUPPORT_EMMC_BOOT SPL_SERIAL SPL_MMC SPL_FS_FAT MMC_SDHCI_AM654 BOARD_LATE_INIT OF_BOARD_SETUP OF_SYSTEM_SETUP WDT WDT_GPIO WATCHDOG WATCHDOG_AUTOSTART SPL_WDT SPL_WDT_GPIO SPL_WATCHDOG').split():
    assert opt(key)=='y', key
for key in ('NET NET_LWIP DM_ETH CMD_NET CMD_FUSE CMD_FUSE_WRITEBUFF K3_FUSE CMD_DFU DFU DFU_MMC SPL_DFU CMD_USB_MASS_STORAGE NET_RANDOM_ETHADDR TI_AM65_CPSW_NUSS CADENCE_QSPI SPL_SPI_LOAD SPL_SPI_FLASH_SUPPORT').split():
    assert opt(key)=='n', key
for key in ('DEFAULT_DEVICE_TREE','OF_LIST','SPL_OF_LIST'):
    assert opt(key)=='"ti/k3-am62l3-evm"', key
assert opt('CORE62L_AM62L32') == ('y' if cores==2 else 'n')
assert opt('SPL_FS_LOAD_PAYLOAD_NAME')=='"u-boot.img"'
assert opt('BOOTCOMMAND')=='"run envboot; run bootcmd_ti_mmc; bootflow scan -lb"'
env = (out/'include/generated/environment.h').read_text()
assert 'dfu_alt_info' not in env
for key in ('bootpart=1:2','bootdir=/boot','mmcdev=1','console=ttyS0,115200n8','boot_targets=mmc0 mmc1'):
    assert key in env, key
report = {'soc':sys.argv[2],'cores':cores,'files':{}}
for name,dt in [('u-boot','dts/dt.dtb'), ('spl/u-boot-spl','spl/dts/dt-spl.dtb')]:
    spl = name.startswith('spl/')
    file = out/dt
    def get(node, prop=None, flags=()):
        return subprocess.check_output(['fdtget',*flags,file,node,*([prop] if prop else [])],text=True).strip()
    def children(node):
        return get(node,flags=['-l']).splitlines()
    def props(node):
        return get(node,flags=['-p']).splitlines()
    assert get('/','model')=='InHand Core62L'
    assert get('/','compatible')=='inhand,core62l ti,am62l3'
    assert get('/memory@80000000','reg',['-t','x'])=='0 80000000 0 40000000'
    assert get('/bus@f0000/system-controller','ti,host-id')=='12'
    assert get('/chosen','stdout-path')=='/bus@f0000/serial@2800000'
    mmc0='/bus@f0000/mmc@fa10000'
    mmc1='/bus@f0000/mmc@fa00000'
    pinbase='/bus@f0000/bus@a80000/pinctrl@4084000/'
    for alt,path,pin,count in [('serial0','/bus@f0000/serial@2800000','uart0',2),('mmc0',mmc0,'mmc0',10),('mmc1',mmc1,'mmc1',7),('','/watchdog','wdt',1)]:
        if alt:
            assert get('/aliases',alt)==path
            assert get(path,'status')=='okay'
        node=pinbase+'core62l-'+pin+'-default-pins'
        assert get(path,'pinctrl-0')==get(node,'phandle')
        assert len(get(node,'pinctrl-single,pins',['-t','x']).split())==count*2
    gpio=pinbase+'core62l-gpio0-default-pins'
    assert get('/bus@f0000/gpio@600000','pinctrl-0')==get(gpio,'phandle')
    assert get(gpio,'pinctrl-single,pins',['-t','x'])=='6c 64007'
    assert get(mmc0,'bus-width')=='8' and 'non-removable' in props(mmc0)
    assert get(mmc1,'bus-width')=='4' and get(mmc1,'max-frequency')=='50000000'
    assert {'no-1-8-v','disable-wp'} <= set(props(mmc1))
    assert get('/watchdog','hw_margin_ms')=='30000' and get('/watchdog','hw_algo')=='toggle'
    assert get('/watchdog','gpios')==get('/bus@f0000/gpio@600000','phandle')+' 1 0'
    if not spl:
        assert 'binman' in children('/')
        assert file.read_bytes()==(out/'dts/upstream/src/arm64/ti/k3-am62l3-evm.dtb').read_bytes()
        assert [n for n in children('/cpus') if n.startswith('cpu@')]==['cpu@'+str(i) for i in range(cores)]
        cluster='/cpus/cpu-map/cluster0'
        assert children(cluster)==['core'+str(i) for i in range(cores)]
        for i in range(cores):
            assert get(cluster+'/core'+str(i),'cpu')==get('/cpus/cpu@'+str(i),'phandle')
        assert get('/bus@f0000/ethernet@8000000','status')=='disabled'
        assert get('/bus@f0000/bus@fc00000/spi@fc40000','status')=='disabled'
        assert not children('/bus@f0000/bus@fc00000/spi@fc40000')
        i2c=get('/aliases','i2c0')
        assert get(i2c,'status')=='okay'
        assert get(i2c+'/pmic@30','compatible')=='ti,tps65214'
    else:
        assert not {'ethernet@8000000','bus@fc00000'} & set(children('/bus@f0000'))
        assert (out/(name+'.bin')).stat().st_size + int(opt('SPL_SIZE_LIMIT_PROVIDE_STACK'),0) <= int(opt('SPL_SIZE_LIMIT'),0)
    assert (out/(name+'.bin')).read_bytes()==(out/(name+'-nodtb.bin')).read_bytes()+file.read_bytes()
    payload = (out/(name+'.bin')).read_bytes()
    for marker in (b'serialnumber=', b'vendor-mac=', b'cannot restore the eMMC partition',
                   b'cannot read eMMC module records'):
        assert (marker in payload) == (not spl), (name, marker)
    for marker in (b'module identity unavailable', b'Net:   ', b'No ethernet found'):
        assert marker not in payload, (name, marker)
    for artifact in (dt,name,name+'.bin'):
        data=(out/artifact).read_bytes()
        report['files'][artifact]={'bytes':len(data),'sha256':hashlib.sha256(data).hexdigest()}
print(json.dumps(report,indent=2))
print('PASS')
