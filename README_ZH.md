# Core62L BSP

[English](README.md) · [版本与变更记录](https://github.com/inhandnet/Core62L/releases) · [参与开发](CONTRIBUTING.md) · [发布流程](RELEASING.md)

Core62L 是一款系统级模块（SOM）。Core62L-EVK 套件由 Core62L 核心板和
Core62L-EVM 开发底板组成。当前开发目标为 TI AM62L31、1 GiB DDR4 和
8 GB eMMC。硬件验证尚未完成，实验性双核配置不能证明 AM62L32 已适配。

本仓库维护板级源代码、构建与验证脚本、系统配置和发布流程。
开发指南和产品资料由独立文档仓库维护。

## 1. 获取源码

使用支持符号链接、区分大小写的 Linux 文件系统。源码、工具链和输出
路径均不能有空格。制作变更记录时需要完整的 Git 历史和标签。

```bash
git clone https://github.com/inhandnet/Core62L.git
cd Core62L
git config --local core.hooksPath .githooks
git config --local commit.template .github/commit-template.txt
```

提交标题使用英文约定式格式，例如 `fix(boot): check the module identity`。
建议在提交正文中使用模板里的双语摘要。PR 标题和每个提交都会在 CI 中检查。

## 2. 编译启动组件与 Linux

推荐使用独立的 Ubuntu 24.04 x86-64 构建环境。先审阅依赖安装脚本，
安装软件包需要管理员权限。其余步骤使用普通用户。工具链和开发测试
输入按固定摘要校验。开发输入仅用于本机验证，不具有生产签名效力。

```bash
bash scripts/ci-prepare-host.sh
gcc=$(bash scripts/setup-toolchain.sh "$PWD/out/compiler")
export CROSS_COMPILE="${gcc%gcc}"
OUT="$PWD/out/build-1" JOBS=4 bash scripts/build-bsp.sh
(cd out/build-1 && sha256sum --check --quiet components.sha256)
```

每次选择全新的输出目录。主要文件如下。

| 路径 | 内容 |
| --- | --- |
| `board-support/` | TI Linux RT、U-Boot、TF-A、OP-TEE 及必要的 TI 固件 |
| `configs/` | 硬件和系统运行所需的内核配置片段 |
| `rootfs/` | 系统输入锁、首次启动及板级配置 |
| `out/build-1/boot/` | 启动阶段组件、tiboot3.bin、tispl.bin、u-boot.img |
| `out/build-1/linux/` | 内核 Image、设备树和模块 |
| `out/build-1/components.sha256` | 构建结果校验清单 |

沿用 TI 的设备树文件名和构建目标，内容已适配 Core62L。不要将这些
中间产物直接当作整盘镜像烧录，也不要安装到 TI 原厂评估板。

## 3. 在本地核验开发镜像

使用与 [输入锁](rootfs/input.lock) 一致的 Debian 13 arm64 压缩包。
缺少该包时可独立完成组件编译。把示例中的路径换成已核实的本地文件。

```bash
/usr/bin/python3 -IB scripts/ci_image.py --components out/build-1 \
  --rootfs /path/to/debian13-arm64-20261201T000000Z.tar.xz --output out/image-1
```

验证程序检查分区、模块、文件和压缩前后的一致性，生成 2 GiB 原始镜像、
压缩文件、软件包清单、SPDX 清单及结构校验记录。开发件未经实板验收，
请勿烧录或分发。板测记录仅适用于实际测试的同一份镜像。

## 4. 首次启动设计

以下为待实板核验的配置。使用独占的 SD 卡，首次启动会在校验后扩展
第二分区。串口配置为 115200 8N1，默认用户为 `debian`，无默认口令。
建议在串口完成登记。FAT 分区上的[配置文件](rootfs/sysconfig.txt)为明文，
支持用户名、口令和 SSH 公钥，登录前请核对主机指纹。

完成登记后第一网口使用 DHCP，第二网口预设直连地址
`192.168.4.100/24`，无默认路由。端口对应和网络恢复需在硬件上验证。
系统含 Avahi、Python 3、pip、venv、串口、CAN、GPIO 绑定和 Docker。
Docker 通过套接字按需启动，首个管理员默认不加入 docker 组。

系统管理器在登记阶段也会请求 30 秒运行期看门狗，驱动接管和实际复位
时间须实测。U-Boot 从 eMMC 读取模块身份并通过设备树传递给 Linux。
不要将设备标识、原始记录或串口日志写入公开报告。

## 5. 自动检查与发布

- PR 和主分支更新会检查提交、生成中英文变更记录预览并编译 BSP 组件。
- 手动运行 CI 时可选整盘校验。此项需要与输入锁完全一致的构建输入附件。
- 经批准的版本标签触发来源核验及双语变更记录。正式发布前，需对同一
  镜像完成实板测试、来源核对和离线签名。先运行只读校验，再由授权人
  明确选择发布。GitHub Actions 会复查草稿与签名，校验失败会阻止发布。

第三方组件的来源及许可分别见 [基线](VENDOR_BASELINE.md) 和
[许可说明](THIRD-PARTY-NOTICES.md)。
