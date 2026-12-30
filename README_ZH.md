# Core62L SDK

映翰通 Core62L 核心板（SOM）和 Core62L-EVM 开发底板的板级支持包，采用 TI AM62L31 处理器。

[English](README.md) · [下载与变更记录](https://github.com/inhandnet/Core62L/releases) · [参与开发](CONTRIBUTING.md) · [发布流程](RELEASING.md) · [安全问题反馈](SECURITY.md)

> **警告：** 插着验签通过的 SDFLASH 卡上电，会直接清除 eMMC 用户区，没有二次确认。操作前请先阅读[第 5 节](#5-构建与烧录固件)。

---

## 目录

- [1. 概述](#1-概述)
  - [1.1 组件](#11-组件)
  - [1.2 目录结构](#12-目录结构)
  - [1.3 版本号](#13-版本号)
- [2. 环境搭建](#2-环境搭建)
  - [2.1 主机系统要求](#21-主机系统要求)
  - [2.2 克隆仓库](#22-克隆仓库)
  - [2.3 安装主机依赖](#23-安装主机依赖)
  - [2.4 工具链](#24-工具链)
  - [2.5 基础根文件系统](#25-基础根文件系统)
- [3. U-Boot 与启动固件](#3-u-boot-与启动固件)
  - [3.1 相关文件](#31-相关文件)
  - [3.2 编译启动固件](#32-编译启动固件)
  - [3.3 编译产物](#33-编译产物)
- [4. Linux 内核](#4-linux-内核)
  - [4.1 相关文件](#41-相关文件)
  - [4.2 编译内核与模块](#42-编译内核与模块)
  - [4.3 检查设备树修改](#43-检查设备树修改)
  - [4.4 校验组件](#44-校验组件)
  - [4.5 不同改动的构建要求](#45-不同改动的构建要求)
- [5. 构建与烧录固件](#5-构建与烧录固件)
  - [5.1 构建固件](#51-构建固件)
  - [5.2 构建产物](#52-构建产物)
  - [5.3 制作 SDFLASH 卡](#53-制作-sdflash-卡)
  - [5.4 已安装 A/B 启动器时烧录](#54-已安装-ab-启动器时烧录)
  - [5.5 烧录空板或替换其他固件](#55-烧录空板或替换其他固件)
  - [5.6 从旧启动器迁移](#56-从旧启动器迁移)
- [6. 分区布局](#6-分区布局)
- [7. 首次启动与登录](#7-首次启动与登录)
  - [7.1 首次登录](#71-首次登录)
  - [7.2 网络与状态命令](#72-网络与状态命令)
  - [7.3 启动日志说明](#73-启动日志说明)
- [8. 系统升级](#8-系统升级)
  - [8.1 恢复出厂](#81-恢复出厂)
- [9. 安全配置](#9-安全配置)
  - [9.1 安全策略](#91-安全策略)
  - [9.2 签名密钥](#92-签名密钥)
  - [9.3 更换存量设备的密钥](#93-更换存量设备的密钥)
  - [9.4 工厂锁定](#94-工厂锁定)
  - [9.5 使用 OP-TEE 存储设备私钥和证书](#95-使用-op-tee-存储设备私钥和证书)
- [10. 硬件参考](#10-硬件参考)
- [11. 独立 SD 开发镜像](#11-独立-sd-开发镜像)
  - [11.1 编译组件](#111-编译组件)
  - [11.2 组装镜像](#112-组装镜像)
  - [11.3 构建带版本的候选镜像](#113-构建带版本的候选镜像)
- [12. 本地检查与发布](#12-本地检查与发布)
- [13. 常见问题](#13-常见问题)

---

## 1. 概述

Core62L-EVK 套件由 Core62L 核心板和 Core62L-EVM 开发底板组成。本 SDK 面向 AM62L31（单核 Arm Cortex-A53）、1 GiB DDR4 和 8 GB eMMC。实验性双核配置不能证明 AM62L32 已适配。

正式版本的适用硬件、验证状态和校验值请查看 [Releases](https://github.com/inhandnet/Core62L/releases)。产品使用指南另行维护。

### 1.1 组件

- **启动固件**：TF-A 2.15、OP-TEE 4.10 和 U-Boot 2026.01，均从源码构建
- **Linux 内核**：TI Linux RT 6.18.38 和 Core62L 设备树
- **根文件系统**：Debian 13（arm64），支持 Wi-Fi、蓝牙、蜂窝网络、CAN、GPIO 和 Docker
- **固件镜像**：SD 安装盘、eMMC 镜像和签名的 A/B 升级包
- **安全功能**：启动链签名、dm-verity、OP-TEE 设备私钥、可配置的登录策略和审计日志

### 1.2 目录结构

```
Core62L/
├── board-support/      # TF-A、OP-TEE、U-Boot、内核源码和 TI 固件
├── configs/            # 内核配置片段和 security.toml
├── filesystem/         # 基础软件包清单、系统文件、initramfs、SD 安装器
├── layout/             # A/B 分区布局
├── rootfs/             # 账号设置和独立 SD 镜像文件
├── scripts/            # 构建、镜像、签名和检查入口
├── tests/              # 主机端测试
├── .github/workflows/  # CI 和发布检查
└── .githooks/          # 提交信息检查
```

构建入口集中在 `scripts/`，本 SDK 没有顶层 Makefile。

> **说明：** 映翰通核心板产品使用相同的烧录步骤、升级方式、命令、配置路径和构建入口。共用名称以 `som` 开头，只有型号、主机名和镜像文件名等产品信息不同。

### 1.3 版本号

| 项目 | 版本 | 查看位置 |
| --- | --- | --- |
| 固件 | `V1.0.2-dev17` | 文件名、`/etc/som-release` 或 `sudo somctl status` |
| U-Boot | `2026.01-core62l-1.0.14` | 串口最先输出的几行 |

`VER` 设置固件版本。`LOADER_VERSION` 设置 U-Boot 版本后缀，默认为 `1.0.14`。以下示例使用带 `-devN` 后缀的本地开发构建。

---

## 2. 环境搭建

### 2.1 主机系统要求

| 项目 | 要求 |
| --- | --- |
| 操作系统 | Ubuntu 24.04 LTS（x86_64） |
| 文件系统 | 区分大小写，支持符号链接 |
| 路径 | 源码、工具和输出路径不能有空格 |
| 权限 | 使用普通用户构建。安装软件包和组装根文件系统时使用 sudo。 |

使用 Bash 和系统自带的 Python，并退出 Python 虚拟环境。

### 2.2 克隆仓库

生成变更记录需要完整的 Git 历史。

```bash
git clone https://github.com/inhandnet/Core62L.git
cd Core62L
git config --local core.hooksPath .githooks
git config --local commit.template .github/commit-template.txt
```

除非另有说明，以下命令均在仓库根目录运行。

### 2.3 安装主机依赖

请先审阅软件包脚本再运行。第二个脚本编译制作升级包所需的 RAUC 1.13 主机工具：

```bash
cat scripts/ci-prepare-host.sh
bash scripts/ci-prepare-host.sh
export RAUC=$(bash scripts/setup-rauc.sh "$PWD/out/rauc")
```

在新终端中复用 RAUC 时，运行 `export RAUC="$PWD/out/rauc/bin/rauc"`。

### 2.4 工具链

安装脚本会下载 Arm GNU Toolchain 15.2.Rel1 AArch64 版本并校验 SHA-256：

```bash
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
gcc=$(bash scripts/setup-toolchain.sh "$PWD/out/compiler")
export CROSS_COMPILE="${gcc%gcc}"
"${CROSS_COMPILE}gcc" -dumpmachine
"${CROSS_COMPILE}gcc" -dumpfullversion
```

预期输出 `aarch64-none-linux-gnu` 和 15.2.x 版本。在新终端中复用已安装的编译器：

```bash
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
export CROSS_COMPILE="$PWD/out/compiler/arm-gnu-toolchain-15.2.rel1-x86_64-aarch64-none-linux-gnu/bin/aarch64-none-linux-gnu-"
```

> **说明：** 离线安装时，把 Arm 原始压缩包路径作为 `setup-toolchain.sh` 的第二个参数。离线编译启动固件时，将 `SOM_FIXTURE_CACHE` 设为存放公开输入文件的目录，文件列表见 [prepare-dev-inputs.sh](scripts/prepare-dev-inputs.sh)。两者都会按固定摘要校验。

### 2.5 基础根文件系统

Debian 13 arm64 基础压缩包 `filesystem/debian/debian13-arm64-base.tar.zst` 使用 Git LFS 存储。克隆后下载：

```bash
git lfs install --skip-repo
git lfs pull
```

需要更换软件包时，修改[软件包清单](filesystem/debian/packages.list)，再到能联网、装有 `mmdebstrap` 和 AArch64 QEMU binfmt 的隔离主机上运行[构建脚本](filesystem/debian/build.sh)，然后将 `BASE` 设为新压缩包的路径：

```bash
sudo bash filesystem/debian/build.sh "$HOME/som-inputs/new-base.tar.zst"
```

Debian 软件包会更新，新压缩包的摘要也会变化。更新 `base.sha256` 前，请检查其中的账号、权限、固件和许可证。不要只为通过校验而修改摘要。

A/B 构建还会校验随源码提供的 [OpenSSL PKCS#11 插件](filesystem/pkcs11-provider)。常规构建无需重编插件。

---

## 3. U-Boot 与启动固件

[第 5.1 节](#51-构建固件)的完整构建已包含这些步骤。本节用于单独检查启动固件的改动。

### 3.1 相关文件

| 文件 | 说明 |
| --- | --- |
| `board-support/ti-u-boot-2026.01+git/configs/am62lx_evm_defconfig` | U-Boot 基础配置 |
| `board-support/ti-u-boot-2026.01+git/board/ti/am62lx/` | Core62L 启动流程、模块身份和环境变量 |
| `board-support/ti-u-boot-2026.01+git/arch/arm/dts/k3-am62l3-evm-u-boot.dtsi` | U-Boot 设备树补充 |
| `board-support/trusted-firmware-a-2.15+git/` | TF-A，由 BL1 初始化 DDR |
| `board-support/optee-os-4.10.0+git/` | OP-TEE 源码 |
| `board-support/prebuilt-images/` | 两件固定摘要的 TI 固件 |

为便于和上游对比，保留了 TI EVM 文件名。产物不适用于 TI 原厂评估板。

> **说明：** TF-A 在 Linux 启动前初始化 DDR，其 DDR4 寄存器表只适用于 1 GiB 核心板。更换内存规格时，只改 Linux 内存节点无法完成适配。

### 3.2 编译启动固件

按第 2.4 节设置工具链，并选择新的输出目录：

```bash
export OUT="$PWD/out/steps-1"
export JOBS=4
mkdir -p "$OUT"
bash scripts/prepare-dev-inputs.sh "$OUT/fixtures"
bash scripts/build-atf.sh
bash scripts/build-optee.sh
u="$PWD/board-support/ti-u-boot-2026.01+git"
bash scripts/build-uboot.sh "$u" "$OUT/uboot" AM62L31
/usr/bin/python3 -I scripts/check-uboot.py "$OUT/uboot" AM62L31
bash scripts/build-boot.sh
```

以上命令生成独立 SD 镜像使用的启动器。A/B 启动器使用 [build-ab-uboot.sh](scripts/build-ab-uboot.sh)，由完整固件构建流程打包。

### 3.3 编译产物

| `$OUT/boot` 下的文件 | 说明 |
| --- | --- |
| `tiboot3.bin` | BL1、TI system firmware、板级配置和证书 |
| `tispl.bin` | BL31、BL32、SPL、TI system firmware、板级配置和证书 |
| `u-boot.img` | U-Boot、U-Boot 设备树和 FIT 摘要 |

---

## 4. Linux 内核

### 4.1 相关文件

设备树位于 `board-support/ti-linux-kernel-6.18.38+git-ti-rt/arch/arm64/boot/dts/ti/`：

| 文件 | 说明 |
| --- | --- |
| `k3-am62l3-core62l.dtsi` | 两份设备树共用的核心板硬件 |
| `k3-am62l3-evm.dts` | 完整的 Core62L-EVM 设备树 |
| `k3-am62l3-core62l.dts` | SD 安装器使用的核心板设备树 |

构建时依次应用 `defconfig`、`ti_arm64_prune.config`、`ti_rt.config`、[hardware.config](configs/hardware.config) 和 [runtime.config](configs/runtime.config)。需要长期保留的配置改动应写入最后两个文件之一。

### 4.2 编译内核与模块

在第 3.2 节使用的终端中继续执行：

```bash
bash scripts/build-linux.sh
dtb="$OUT/linux/arch/arm64/boot/dts/ti/k3-am62l3-evm.dtb"
/usr/bin/python3 -I scripts/check-linux.py "$dtb" AM62L31
cat "$OUT/linux/include/config/kernel.release"
```

| `$OUT/linux` 下的文件 | 说明 |
| --- | --- |
| `arch/arm64/boot/Image` | 内核镜像 |
| `arch/arm64/boot/dts/ti/k3-am62l3-*.dtb` | Core62L 设备树 |
| `modules.order`、`**/*.ko` | 模块清单和内核模块 |

### 4.3 检查设备树修改

以下命令只在单独目录中编译设备树，结果不能用于组装镜像。

```bash
(
  set -e
  export OUT="$PWD/out/dtb-only"
  bash scripts/build-linux.sh dtb
  /usr/bin/python3 -I scripts/check-linux.py \
    "$OUT/linux/arch/arm64/boot/dts/ti/k3-am62l3-evm.dtb" AM62L31
)
```

### 4.4 校验组件

```bash
bash scripts/check-components.sh "$OUT"
(cd "$OUT" && sha256sum --check --quiet components.sha256)
/usr/bin/python3 -IB scripts/check_image.py --components "$OUT"
```

带 `--quiet` 的命令成功时没有输出，请确认退出码为 0。

### 4.5 不同改动的构建要求

| 改动类型 | 生成新固件所需步骤 |
| --- | --- |
| 设备树、内核源码或配置 | 换新 `OUT` 完整构建 |
| DDR、TF-A、OP-TEE 或 U-Boot | 换新 `OUT` 完整构建 |
| 启动器版本、TA 公钥、工厂锁定或分区布局 | 换新 `OUT` 完整构建 |
| 系统文件、服务或 `security.toml` 策略 | 沿用 `OUT`，换新 `BUILD_DIR` 后执行 `build-ab.sh images` |

---

## 5. 构建与烧录固件

### 5.1 构建固件

SDK 默认使用 TI 公开的 `custMpk` 开发密钥签名。未设置 `KEYS` 时，启动链、FIT 镜像和 RAUC 都使用该密钥。构建 OP-TEE 时需提供独立的可信应用公钥。内置的 PKCS#11 应用随 BL32 一起由启动链验证。开发密钥目录为 `${XDG_CACHE_HOME:-$HOME/.cache}/core62l/ti-dev`。

> **安全说明：** TI 开发私钥是公开的，无法证明固件由谁构建。默认镜像用于评估和开发。产品出货前，请按[第 9.2 节](#92-签名密钥)换成自己的密钥。禁止将 TI 密钥用于生产或烧写 eFuse。

每次完整构建都使用新的 `OUT`：

```bash
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
export CROSS_COMPILE="$PWD/out/compiler/arm-gnu-toolchain-15.2.rel1-x86_64-aarch64-none-linux-gnu/bin/aarch64-none-linux-gnu-"
export RAUC="$PWD/out/rauc/bin/rauc"
unset BASE KEYS BUILD_DIR FACTORY_RECORD POLICY SDFLASH_LEGACY_PREFIX LOADER_VERSION
export OUT="$HOME/som-build-01"
export VER=V1.0.2-dev17 JOBS=4
bash scripts/build-ab.sh
(cd "$OUT/build/package/images" && sha256sum -c SHA256SUMS)
```

只修改策略或根文件系统时，保留 `OUT`、`BASE`、`VER` 和已有的 `KEYS` 设置，换用新的 `BUILD_DIR` 重新生成镜像：

```bash
export BUILD_DIR="$HOME/som-images-02"
export POLICY="$PWD/configs/security.toml"
bash scripts/build-ab.sh images
(cd "$BUILD_DIR/package/images" && sha256sum -c SHA256SUMS)
```

### 5.2 构建产物

| 文件 | 用途 |
| --- | --- |
| `Core62L-SDFLASH-*.img.xz` | SD 卡安装盘。校验板型、目标介质和载荷后写入 eMMC。 |
| `Core62L-BURN-*.img` | eMMC 用户区初始镜像，SDFLASH 内含同一份镜像。 |
| `Core62L-*.raucb` | 签名升级包，适用于已使用本 A/B 布局的系统 |
| `SHA256SUMS` | 用于发现传输错误的校验值 |

构建过程会校验分区表、U-Boot 环境、启动证书、FIT 签名、dm-verity 和 RAUC 内容。`PENDING-VALIDATION.txt` 表示该构建尚未经过板测。

### 5.3 制作 SDFLASH 卡

写卡会清除整张卡。对比插卡前后的 `lsblk` 输出，将 `/dev/sdX` 替换为整张卡的设备名，不要使用分区名：

```bash
lsblk -o NAME,SIZE,MODEL,TRAN,MOUNTPOINTS
sudo umount /dev/sdX?*
xz -dc Core62L-SDFLASH-*.img.xz | sudo dd of=/dev/sdX bs=4M conv=fsync status=progress
sync
```

如果卡没有挂载，`umount` 会报错，可以继续。也可以用 Armbian Imager（**Use Custom Image**）或 balenaEtcher 直接写入 `.img.xz` 文件。

**可选：先改好设置。** 写完卡以后，在电脑上（Windows 也可以）打开 `SDFLASH` 盘，用文本编辑器修改 [sysconfig.txt](rootfs/sysconfig.txt)，可以设置用户名、密码、SSH 公钥、主机名和时区。不要改文件名，改完安全弹出。安装程序会把它带进新系统，第一次开机读取后删除。卡上的那份会保留，保存或转交安装卡之前，请删掉里面的密码。

### 5.4 已安装 A/B 启动器时烧录

> **警告：** 此操作会清除 eMMC 用户区，请先备份数据。SDFLASH 也能重装相同或更旧的版本，请妥善保管安装卡。

1. 连接 UART0，参数为 115200 8N1。断电插卡，保持正常的 eMMC 启动设置，再上电。
2. 确认串口出现以下内容：

   ```
   startup: boot medium eMMC (mmc0)
   startup: checking SD for flasher.itb
   SDFLASH card; starting the flasher
   ```

3. 保持供电，直到出现 `done:` 和 `written to the eMMC`。
4. 拔出 SD 卡，板子会自动从 eMMC 重启。

无卡或插入普通数据卡不影响 eMMC 启动。安装器签名被拒绝时，U-Boot 会输出 `SDFLASH card not used` 并继续从 eMMC 启动。如果 ROM 是从 SD 卡启动的，U-Boot 会停止启动。

### 5.5 烧录空板或替换其他固件

eMMC 为空，或板上启动器不检查 SD 卡时，使用本方法。步骤仅适用于默认从 eMMC 启动、J10 为 2×20 排针的 Core62L-EVM V1.0。若底板不同，请先核对对应资料。

1. 完全断电。从 J10 的 1、2 脚一端数，在第 15 对（**29–30 脚**）插上跳帽，将 BOOTMODE[9] 置 1。其他跳线保持不变。
2. 插卡上电，确认 U-Boot 版本为 `1.0.14`，并出现以下内容：

   ```
   Trying to boot from MMC2
   startup: boot medium SD card (mmc1)
   SDFLASH card; starting the flasher
   ```

3. 等待出现 `done:` 和 `written to the eMMC`。
4. **先断电**，再拔卡并取下跳帽，然后重新上电。
5. 确认出现 `startup: boot medium eMMC (mmc0)` 和新固件版本。

安装器只使用核心板硬件，因此型号显示为 `InHand Core62L (core only)`。安装后的系统显示 `InHand Core62L on Core62L-EVM`。

### 5.6 从旧启动器迁移

如果旧启动器报 `installer boot required`，请查看串口中的 `Kernel command line`。安装器默认只接受 `som.flasher=1`。迁移获批后，将 `SDFLASH_LEGACY_PREFIX` 设为旧参数中 `.flasher=1` 前的部分，重新构建，完成后取消该变量。

> **警告：** 插着此卡上电后，旧启动器可能立即擦除 eMMC。

---

## 6. 分区布局

eMMC 布局由 [layout.toml](layout/layout.toml) 定义：

| 分区 | 起始位置 | 大小 | 内容 |
| --- | ---: | ---: | --- |
| `loader` | 1 MiB | 15 MiB | `tiboot3.bin`、`tispl.bin`、`u-boot.img` |
| `boot_a` | 16 MiB | 32 MiB | A 槽签名 FIT |
| `rootfs_a` | 48 MiB | 384 MiB | A 槽只读 EROFS 和 dm-verity 数据 |
| `boot_b` | 432 MiB | 32 MiB | B 槽签名 FIT |
| `rootfs_b` | 464 MiB | 384 MiB | B 槽只读 EROFS 和 dm-verity 数据 |
| `audit` | 848 MiB | 32 MiB | 审计日志 |
| `persist` | 880 MiB | 32 MiB | 持久化系统数据和 OP-TEE 密文 |
| `userdata` | 912 MiB | 剩余空间 | 可写系统层和用户数据 |

初始镜像的分区表只有 `loader`，U-Boot 会在首次启动时添加其他分区。A 槽初始为已确认系统，B 槽为空。

---

## 7. 首次启动与登录

### 7.1 首次登录

系统在第一次开机时自动完成设置，不需要串口，也不用重启。初始账号：

| 用户名 | 初始密码 |
| --- | --- |
| `debian` | `123456` |

1. 用 UART0（115200 8N1）或 SSH 登录。第二个网口的地址固定为 `192.168.4.100`，可以直连电脑：`ssh debian@192.168.4.100`。
2. 输入初始密码。系统会要求再输入一次当前密码，然后设置新密码。新密码至少 12 个字符，并包含小写字母、大写字母、数字、符号中的至少三类。
3. 用 SSH 改完密码后，连接会断开，请用新密码重新登录。

改密码之前，初始密码不能进入命令行，不能执行命令，也不能传输文件。在 `sysconfig.txt`（[第 5.3 节](#53-制作-sdflash-卡)）里设置了符合要求的密码时，直接使用该密码，没有这一步。不符合要求的密码，首次登录时也必须修改。

> **警告：** 初始密码是公开的，谁先登录，谁就能设置新密码。请在直连或可信的网络里完成首次登录，或者在安装前用 `sysconfig.txt` 设好自己的密码。

`sysconfig.txt` 有错误时，串口会提示，并使用默认设置。每块板会生成自己的 SSH 主机密钥，root 保持锁定。

### 7.2 网络与状态命令

| 接口 | 默认配置 |
| --- | --- |
| 第一网口 | IPv4 DHCP |
| 第二网口 | 静态地址 `192.168.4.100/24`，无默认路由 |
| 蜂窝模组 | 插入支持的模组和 SIM 卡后自动拨号。APN 按 SIM 卡运营商选择，优先使用以太网。 |

以下命令只读取系统状态：

```bash
sudo somctl status
sudo somctl security
sudo somctl audit
nmcli device status
mmcli -L
bluetoothctl show
```

> **说明：** 蜂窝数据可能产生费用。如需关闭自动拨号，运行 `sudo nmcli connection modify cellular connection.autoconnect no`。如需手动设置 APN，运行 `sudo nmcli connection modify cellular gsm.auto-config no gsm.apn <apn>`。

Docker 在首次使用时启动。已有容器时，会在开机后自动启动。首个用户默认不加入 `docker` 组。该用户无需 sudo 即可查看日志，使用串口、GPIO、I2C 和 SPI 设备，也可直接运行 `ifconfig` 等诊断命令。修改网络设置可能仍需 sudo。

### 7.3 启动日志说明

串口会保留内核消息和服务状态。以下消息可能出现在正常工作的开发板上：

| 消息 | 含义与处理 |
| --- | --- |
| `low voltage detected, date/time is not reliable until set` | RTC 曾经断电或从未校时。联网并等待时间同步。如果断电重启后再次出现，请检查 RTC 备用供电。 |
| `Use random MAC address` | 板上没有出厂身份记录。第一网口使用芯片内置地址，第二网口每次启动使用随机地址。 |
| `Fixed dependency cycle(s)` | 提示信息，表示内核已处理显示设备之间的引用。 |

用 `date -u` 和 `chronyc tracking` 检查时间。

U-Boot 已关闭网络功能。它从 eMMC 的 boot0 或 boot1 读取序列号和网口地址，再传给 Linux。没有有效记录的板子仍会正常启动。

---

## 8. 系统升级

系统升级使用 [RAUC](https://rauc.io/)。`rauc install` 将升级包写入非活动槽，单独重启后启用新版本：

```bash
sudo rauc install /path/to/Core62L-V1.0.2-dev17.raucb
sudo reboot
```

重启后检查活动槽和状态：

```bash
sudo rauc status
```

> **说明：** `sudo somctl update <升级包>` 是可选的快捷命令，内部运行 `rauc install`，并把结果写入审计日志。`sudo somctl status` 会同时显示固件版本和 RAUC 状态。两种方式都由 RAUC 检查签名、产品和版本。

只有首次设置已完成、挂载正常且 dm-verity 健康，新槽才会被确认。连续三次启动未确认后，下一次启动会回到原来的槽。共享启动器和用户数据不会回退。

- 默认策略禁止安装比当前运行版本更旧的固件，SDFLASH 不受此限制。
- 旧的独立 SD 系统不能直接安装 `.raucb` 文件。
- 签名密钥相同时，只有升级包中的 `LOADER_VERSION` 更高才会更新共享启动器。

旧版系统升级到支持 OP-TEE 私钥的版本时，请沿用原签名信任链并提高启动器版本。PKCS#11 可信应用内置在 BL32 中。先用新 `OUT` 完整构建，再使用 `images` 模式。

### 8.1 恢复出厂

仅适用于同时包含重置命令和配套 initramfs 的 eMMC A/B 固件。已发布的 V1.0.1 没有此功能。可在板上执行 `sudo somctl factory-reset --help` 查看用法，这条命令不会申请重置。

> **数据会丢失。** 请先将需要的文件备份到板外，拔掉 SDFLASH 卡。恢复出厂会重新格式化 `/userdata`，清除本地账户、网络配置、SSH 主机密钥、后装软件、Docker 数据和系统可写层的其他改动。A/B 两槽的固件、`/persist` 和 `/audit` 保留。该操作无法保证安全擦除整机数据。

等当前槽确认成功、升级结束后，用管理员账户登录设备，执行以下命令申请重置。

```bash
sudo somctl factory-reset
```

直接回车取消。输入 `y` 确认后立即重启。系统核对槽位和原文件系统 UUID，清除本次请求标记后再格式化分区。设置完成前请保持供电。如果启动异常，请先确认 `/persist` 已挂载且 `/persist/.som-factory-reset` 不存在，再写入新数据。残留的请求可能在下次启动时触发重置。

按[首次登录](#71-首次登录)在可信网络或串口上重新登录。原来的 `sysconfig.txt` 通常已删除，系统将使用默认账户 `debian`，首次登录须修改初始密码。重新连接 SSH 前，先通过串口核对新的主机指纹。执行 `sudo somctl audit`，查看本次启动是否有 `factory-reset result=done`。只有请求记录无法确认重置成功。`cancelled` 表示请求已撤销。如果看到 `failed`，请先检查分区和审计日志。

**恢复出厂不会注销设备身份。** 重新设置的首个账户会加入 `tee` 组，仍可调用原有 [OP-TEE 设备私钥](#95-使用-op-tee-存储设备私钥和证书)签名。设备转交或退役前，请在平台吊销设备凭证，并按规程另行清理留存的密钥。

---

## 9. 安全配置

### 9.1 安全策略

编辑 [security.toml](configs/security.toml)，或用 `POLICY` 指定本地副本。策略随系统 initramfs 一起签名。

| 配置段 | 控制内容 |
| --- | --- |
| `[ota]` | 降级策略：`current`、`minimum` 或 `none` |
| `[audit]` | 访问事件日志 |
| `[ssh]` | SSH 密码登录。关闭前先测试公钥登录和串口登录。 |
| `[account]` | 密码长度、字符种类和登录失败锁定 |
| `[provision]` | 工厂锁定，默认关闭 |

审计事件同时写入 journal 和 `/audit/som.log`。日志按 1 MiB 轮转，保留 16 份，不记录 sudo 命令参数。

### 9.2 签名密钥

自定义构建时，将 `KEYS` 设为仓库外的目录，并在构建前检查：

```bash
export KEYS=/path/to/som-keys
python3 -IB scripts/sdk-security.py check --keys "$KEYS"
```

| `KEYS` 下的路径 | 用途 |
| --- | --- |
| `boot/custMpk.key`、`boot/custMpk.crt` | 启动链和 SPL，RSA-4096，指数 65537 |
| `fit/som.key`、`fit/som.crt` | 系统和安装器 FIT，使用另一对 RSA-4096 密钥 |
| `optee/ta-public.pem` | OP-TEE 可信应用公钥，RSA-3072 或 4096，指数 65537 |
| `ota/signer.key`、`ota/signer.crt`、`ota/keyring.pem` | RAUC 签名密钥、证书和信任证书 |

不同用途使用不同密钥。目录权限设为 0700，私钥权限设为 0600 或 0400。不要上传私钥、工厂记录或整个输出目录。

[sdk-security.py](scripts/sdk-security.py) 还提供：

- `init-dev`：单独创建 TI 开发密钥目录，FIT 文件名为 `fit/custMpk.key` 和 `fit/custMpk.crt`。
- `init-test`：创建有效期 30 天的独立测试凭据。

### 9.3 更换存量设备的密钥

- **RAUC**：先用旧密钥签发一个同时信任新旧证书的升级包。验证新签名和回退后，再移除旧证书。
- **FIT**：两个槽共用一个启动器，因此普通升级会拒绝不同的 FIT 公钥。
- **启动根密钥**：已锁定的设备始终需要芯片中已烧写的密钥。

### 9.4 工厂锁定

标准构建关闭工厂锁定。启用时需要单独审批、专用的完整构建、非测试密钥和外部 `FACTORY_RECORD`。

> **警告：** 设备锁定不可逆。请先在专用硬件上验证供电、复位、器件类型和恢复方法。

### 9.5 使用 OP-TEE 存储设备私钥和证书

本节使用本分支的 eMMC A/B 开发固件。已发布的 V1.0.1 和独立 SD 开发镜像不提供这套命令。先用测试身份在可信网络验证双向 TLS。芯片未锁定时仅用测试密钥。

```text
Linux 应用 (curl)
  ├─ ca.crt          → 验证服务器证书
  ├─ 设备证书 URI    → OpenSSL 读取 OP-TEE 中的设备证书，发给服务器
  └─ client-01.pem   → OpenSSL → PKCS#11 → OP-TEE 用私钥签名，返回签名
                                            └─ tee-supplicant 将密文保存在 /persist/tee
```

`client-01.pem` 只保存私钥引用，复制它无法备份私钥。`/persist/tee` 的密文与设备绑定。**只给可信账户授权。** `root` 和 `tee` 组成员都能调用已有的设备私钥签名、管理存储对象。加入该组后可使用令牌上的全部密钥。

**开始前，在板上以 `debian` 登录并检查权限。** 全新安装时，首次设置创建的账户会加入 `tee` 组。旧系统 OTA 升级会保留原账户，该账户可能尚未加入。

```bash
getent group tee
id -nG
```

- `getent` 没有输出，说明找不到该组。请先停下，由管理员在板上执行 `sudo systemctl status tee-supplicant --no-pager`、`findmnt /persist` 和 `ls -l /dev/tee0`，确认固件和启动器支持 OP-TEE。解决服务或安装问题后再继续，不要放宽设备节点权限。
- `id -nG` 已列出 `tee` 时跳过授权。若组存在但当前会话中缺少它，再查 `id -nG debian`。若已列出 `tee`，退出后重新登录即可。
- 只有账户尚未入组且已获准使用全部设备密钥时，才由管理员在板上执行下一条命令。

```bash
sudo usermod -aG tee debian
```

退出原会话，以 `debian` 重新登录。确认 `id -nG` 已列出 `tee`，且 `tee-key status` 显示 `tee-supplicant: active` 后再传输私钥。

**1. 电脑窗口 1，普通账户。** 安装 OpenSSL 3 和 OpenSSH 客户端。将 [filesystem/tee-examples](filesystem/tee-examples) 的脚本复制到只有自己能访问的空目录，在该目录运行下列一条命令。把本节中的 `192.0.2.1` 换成电脑地址，`192.0.2.2` 换成板子地址。

Linux 终端

```bash
bash test-server.sh 192.0.2.1
```

Windows 命令提示符（可用 Git for Windows 自带的 OpenSSL）

```bat
test-server.bat 192.0.2.1
```

看到 `Waiting for the device` 后保持窗口打开，允许板子连接 TCP 8443。脚本会在 `certs` 中生成测试证书。`ca.key` 和 `server.key` 只留在电脑。

**2. 电脑窗口 2，普通账户，同一目录。** Windows 命令提示符与 Linux 终端相同。传输私钥前先核对 SSH 主机指纹并检查板子。

```bash
ssh debian@192.0.2.2 "tee-key status && tee-key list"
```

确认服务显示 `active`，密钥列表中没有 `client-01`。只在首次使用时传输测试身份。逐行执行，失败就停下。

```bash
ssh debian@192.0.2.2 "mkdir -m 700 tee-demo /dev/shm/tee-demo"
scp certs/device.key debian@192.0.2.2:/dev/shm/tee-demo/
scp certs/device.crt certs/ca.crt update-cert.sh debian@192.0.2.2:tee-demo/
ssh debian@192.0.2.2
```

**3. 板子，`debian` 账户。** 明文私钥暂存在 `/dev/shm`。导入后删除板上临时副本，再验证配对并写入单张设备证书。电脑仍保留测试私钥。导入支持无密码 PEM 或 DER，类型为 EC P-256、P-384、P-521 或 RSA 2048、3072、4096。

```bash
cd ~/tee-demo &&
tee-key import client-01 /dev/shm/tee-demo/device.key &&
shred -u /dev/shm/tee-demo/device.key &&
tee-key test client-01 device.crt &&
tee-key cert client-01 device.crt &&
tee-key list
```

`client-01` 行末应出现 `certificate`。如果导入失败，请清理刚上传到 `/dev/shm/tee-demo` 的明文副本。已有同名私钥时不要重复导入。如果仅缺少证书，核实身份后在 `~/tee-demo` 执行 `tee-key test client-01 device.crt && tee-key cert client-01 device.crt`。

**4. 板子，`debian` 账户。** 从 OP-TEE 读取证书，交给 curl 完成双向认证。本版 curl 的 `--cert` 不能直接接收证书 URI。若升级后旧的 OpenSSL 配置仍生效，先在当前终端执行 `export OPENSSL_CONF=/etc/ssl/openssl-tee.cnf`。

```bash
cd ~/tee-demo && openssl x509 -in 'pkcs11:token=device;object=client-01;type=cert' |
  curl -sS --cacert ca.crt --cert /dev/stdin --key client-01.pem \
  -o /dev/null -w '%{http_code}\n' https://192.0.2.1:8443/
```

应返回 `200`。在板上同一终端再试一次，这次不带客户端证书和私钥。

```bash
curl -sS --cacert ca.crt -o /dev/null -w '%{http_code}\n' https://192.0.2.1:8443/
```

服务器应拒绝连接，提示 `certificate required`。电脑窗口 1 按 Ctrl+C 停止服务。下次用原目录启动服务器，再做第 4 步。每台板子用独立的测试目录和身份。

**可选的 C 客户端。** 保持测试服务器运行，已停止时在原目录重新启动。板上默认没有编译器。请在装有 GCC、`libcurl4-openssl-dev` 和 `libssl-dev` 的 Debian 13 arm64 开发机上，以普通账户进入 [filesystem/tee-examples](filesystem/tee-examples) 后编译并传输。

```bash
gcc -Wall -O2 https-tee.c -o https-tee -lcurl -lcrypto &&
scp https-tee debian@192.0.2.2:tee-demo/
```

板上以 `debian` 执行，四个参数依次为 HTTPS 地址、验证服务器的 CA、设备密钥名、私钥引用文件。

```bash
cd ~/tee-demo && ./https-tee https://192.0.2.1:8443/ ca.crt client-01 client-01.pem
```

[https-tee.c](filesystem/tee-examples/https-tee.c) 按 URI 从 OP-TEE 读取设备证书，在内存中交给 libcurl，通过 `client-01.pem` 调用私钥签名。成功时先显示 `OP-TEE certificate: client-01`，再显示 `HTTP 200`。

**换证。** 在板上以 `debian` 进入 `~/tee-demo`。先核实新证书的设备身份和平台授权。将新签发的单张 PEM 设备证书保存为 `new.crt`。本例的 `ca.crt` 同时签发了客户端和服务器证书，实际部署应给脚本传入受信任的客户端 CA。

```bash
bash update-cert.sh client-01 new.crt ca.crt device.crt
```

脚本检查信任链、有效期、用途、私钥配对及旧证书一致性，备份为 `device.crt.bak`，写入后按 URI 读回比对，再更新 `device.crt`。重载应用并重新验证连接。`tee-key cert` 本身先删除旧证书再写入，不检查配对。中途失败时保留备份并核对两处证书。

**其他方式。** 在板上用 `tee-key new client-02 /CN=device-02` 直接生成私钥和签名请求，续签用 `tee-key csr client-02 /CN=device-02 -o renew.csr`。需要加密导入时，在板上用 `tee-key transport` 导出传输公钥，核对后转到 Linux 电脑，用 `bash tee-encrypt transport.pem certs/device.key device.enc` 加密，再将 `device.enc` 传到原板作为 `import` 的输入。用 `tee-key` 查看全部命令。

[恢复出厂](#81-恢复出厂)保留已存入 OP-TEE 的密钥和证书。继续使用原身份时，请恢复引用文件、CA 和应用配置。转交设备前须在业务平台吊销原身份。`tee-key reset` 会清空整套安全存储，无法撤销。

---

## 10. 硬件参考

下表列出软件配置。连接设备前，请确认底板版本和接口位置。

| 功能 | 配置 |
| --- | --- |
| 内存 | 1 GiB DDR4，起始地址 `0x80000000` |
| 存储 | `mmc0` eMMC、`mmc1` SD 卡、`mmc2` SDIO Wi-Fi。SD 卡和 U 盘可用 FAT32、exFAT 或 ext4。 |
| 调试串口 | UART0，`ttyS0`，115200 8N1 |
| 串口 | UART1（RS-485）、UART4 |
| 以太网 | 两个 10/100 Mbps RMII 网口 |
| CAN | `can0`（MCAN0）、`can1`（MCAN2） |
| 无线 | RTL8821CS，SDIO Wi-Fi 和 UART 蓝牙 |
| 蜂窝网络 | 支持 EC200M、EC200S 和 EC200G USB 模组 |
| 显示 | 1024×600 LVDS 屏，使用 SN65DSI83 桥接芯片 |
| 触摸 | 可选的 I2C 触摸屏 |
| USB | 两个 USB 主机控制器 |
| 音频 | TLV320AIC3106 耳机和麦克风 |
| 模拟输入 | 四路 ADC |
| SPI | SPI0 连接 SPI NOR Flash |
| RTC | PCF8563（`rtc0`）、SoC RTC（`rtc1`） |
| 看门狗 | 外部 GPIO 看门狗，内核超时设置为 30 秒 |

驱动或服务正常运行不能证明接口可用。请在目标底板上逐项测试所需接口。

---

## 11. 独立 SD 开发镜像

这是较早的开发方式，直接从 SD 卡运行 Debian。它不会安装到 eMMC，与第 5 节的 A/B 固件相互独立。

### 11.1 编译组件

```bash
export JOBS=4
export OUT="$PWD/out/build-1"
bash scripts/build-bsp.sh
(cd "$OUT" && sha256sum --check --quiet components.sha256)
```

### 11.2 组装镜像

使用[输入锁](rootfs/input.lock)指定的压缩包。构建时会核对大小、摘要和软件包清单。它与第 5 节的 `BASE` 不是同一个文件。

```bash
base=/path/to/debian13-arm64-20261201T000000Z.tar.xz
img="$PWD/out/image-1"
/usr/bin/python3 -IB scripts/ci_image.py --components "$OUT" \
  --rootfs "$base" --output "$img"
/usr/bin/python3 -IB scripts/check_image.py --components "$OUT" \
  --image "$img/core62l-development.img"
xz --test "$img/core62l-development.img.xz"
sha256sum "$img/core62l-development.img.xz"
sfdisk --list "$img/core62l-development.img"
```

| 区域 | 起始扇区 | 初始大小 | 内容 |
| --- | ---: | ---: | --- |
| 保留区 | 0 | 1 MiB | MBR 和对齐空间 |
| BOOT，FAT32 | 2,048 | 64 MiB | 启动器和 `sysconfig.txt` |
| rootfs，ext4 | 133,120 | 1,983 MiB | 内核、设备树、模块和 Debian |

首次启动会将根分区扩展到整张卡，然后按第 7.1 节使用 [sysconfig.txt](rootfs/sysconfig.txt)。

> **说明：** 此镜像尚未通过硬件验证。请将 `verified.json`、`packages.tsv` 和 SPDX 文件与对应镜像一起保存。

### 11.3 构建带版本的候选镜像

供版本维护者使用。请在已审阅提交的独立干净工作区中运行，输出目录放在仓库之外：

```bash
work="$HOME/som-candidate-1"
export JOBS=4
/usr/bin/python3 -IB scripts/build_candidate.py --version V1.0.0 \
  --toolchain /path/to/arm-gnu-toolchain-15.2.rel1-x86_64-aarch64-none-linux-gnu.tar.xz \
  --rootfs /path/to/debian13-arm64-20261201T000000Z.tar.xz --output "$work"
(cd "$work" && sha256sum --check candidate.sha256)
/usr/bin/python3 -IB scripts/check_image.py --components "$work/components" \
  --image "$work/image/core62l-V1.0.0.img" --candidate V1.0.0 "$(git rev-parse HEAD)"
```

镜像在 `/etc/som-release` 中记录版本和源码提交。脚本不会创建标签、上传文件或测试硬件。测试和发布必须使用同一份压缩文件，具体步骤见[发布流程](RELEASING.md)。

---

## 12. 本地检查与发布

提交 PR 前，请运行测试并预览中英文变更记录：

```bash
/usr/bin/python3 -B -m unittest discover -s tests -v
/usr/bin/python3 -B scripts/changelog.py --preview --ref HEAD --output out/notes
cat out/notes/CHANGELOG.en.md
cat out/notes/CHANGELOG.zh.md
```

| 流程 | 用途 |
| --- | --- |
| [CI](.github/workflows/ci.yml) | 检查提交、运行测试、预览变更记录并编译组件。可选的镜像任务不会上传镜像。 |
| [Release image](.github/workflows/release.yml) | 从源码构建版本标签，生成中英文变更记录并自动发布。手动运行时只构建候选镜像。 |
| [Record board test](.github/workflows/record-board-test.yml) | 为已发布的镜像补充板测结果。 |

提交标题使用英文约定式格式，例如 `fix(boot): check the module identity`。CI 通过不代表可以发布。

另见 [TI 源码基线](VENDOR_BASELINE.md)和[第三方许可](THIRD-PARTY-NOTICES.md)。

---

## 13. 常见问题

| 现象 | 检查方法 |
| --- | --- |
| 输出目录或编译器目录已存在 | 复用编译器，为本次构建换用新的 `OUT` 或 `BUILD_DIR`。 |
| 编译器目标架构不对 | 检查完整的 `CROSS_COMPILE` 路径，包括末尾的连字符。 |
| 开发输入缺失或被拒绝 | 检查网络，或对照固定摘要核对缓存文件。 |
| 缺少内核选项 | 检查配置片段，以及生成的 `linux/.config` 中该选项的依赖。 |
| 设备树、内存或模块不匹配 | 换用新的 `OUT` 完整构建。 |
| 基础压缩包被拒绝 | 对照相应的锁文件，检查文件名、大小和摘要。 |
| 启用的服务清单不一致 | 审阅服务变化，再更新 `filesystem/debian/enabled-units.list`。 |
| SDFLASH 卡没有生效 | 从串口确认启动器版本和启动介质，再参阅第 5.5 节。 |
