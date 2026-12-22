# Core62L BSP

[English](README.md) · [版本与变更记录](https://github.com/inhandnet/Core62L/releases) · [参与开发](CONTRIBUTING.md) · [发布流程](RELEASING.md)

Core62L 是一款系统级模块（SOM）。Core62L-EVK 套件由 Core62L 核心板和
Core62L-EVM 开发底板组成。当前开发目标为 TI AM62L31、1 GiB DDR4 和
8 GB eMMC。硬件验证尚未完成，实验性双核配置不能证明 AM62L32 已适配。

本仓库维护板级源代码、构建与验证脚本、系统配置和发布流程。
开发指南和产品资料由独立文档仓库维护。

> **需要生成 SDFLASH、eMMC BURN 和 RAUC OTA 时，直接阅读[第 12 节](#ab)。**
> 该流程使用外置密钥和独立的 A/B 布局，板测尚未完成。**插着验签通过的刷机卡上电会自动清除 eMMC 用户区。**

<a id="contents"></a>

## 目录

1. [仓库结构与构建路线](#overview)
2. [主机环境与获取源码](#setup)
3. [工具链与完整构建](#full)
4. [分步编译 · TF-A 与 OP-TEE](#firmware)
5. [U-Boot、SPL 与启动分区](#uboot)
6. [Linux RT、设备树与模块](#kernel)
7. [组件校验与排查](#verify)
8. [Debian 13 开发镜像](#image)
9. [SD 分区布局与写卡前核对](#partition)
10. [首次启动与板级验证](#board)
11. [本地检查、GitHub Actions 与正式发布](#ci)
12. [Core62L-EVM 的 A/B 固件与安全配置](#ab)

<a id="overview"></a>

## 1. 仓库结构与构建路线

本 BSP 面向 Core62L 核心板及其配套底板。所有命令从仓库根目录运行。
完整编译与分步编译是两条独立路线。请为每条路线使用独立的输出目录，
后续核验及组装镜像始终引用同一套组件。

| 目标 | 入口 | 结果 |
| --- | --- | --- |
| 一次编译启动链和内核 | [完整构建](#full) | 加载器、内核、设备树、模块和摘要 |
| 快速核对设备树修改 | [Linux](#kernel) | 生成并检查 DTB |
| 排查启动链的某个阶段 | [固件](#firmware) 和 [U-Boot](#uboot) | 各阶段有独立的中间文件 |
| 组装开发镜像 | [SD 镜像](#image) | 另需与输入锁一致的 Debian 压缩包 |
| 核对拟提交的修改 | [CI 与发布](#ci) | 测试、双语变更记录预览和构建检查 |

本仓库构建的是开发件。使用硬件前请先到 [Releases](https://github.com/inhandnet/Core62L/releases)
确认正式版本、硬件适用范围和校验清单。

### 脚本在哪里

TI SDK 中常见的 `bin/` 构建入口，在这里集中于 `scripts/`。工具链安装入口为
[setup-toolchain.sh](scripts/setup-toolchain.sh)，统一构建入口为
[build-bsp.sh](scripts/build-bsp.sh)。交叉编译器安装后的 `bin/` 存放可执行文件。

| 目录 | 用途 |
| --- | --- |
| [board-support](board-support/) | TI 源码、Core62L 板级差异和两件必需的 TI 固件 |
| [configs](configs/) | 硬件和系统运行所需的内核配置片段 |
| [rootfs](rootfs/) | Debian 输入锁、首次登记、网络和系统服务 |
| [scripts](scripts/) | 工具链、交叉编译、镜像检查与发行验证 |
| [tests](tests/) | 主机端测试，包含阻止错误发布的反例 |
| [.github/workflows](.github/workflows/) | CI、版本标签检查、经批准的草稿发布 |
| [.githooks](.githooks/) | 本地提交信息检查 |

<a id="setup"></a>

## 2. 主机环境与获取源码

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

推荐使用独立的 Ubuntu 24.04 x86-64 环境。构建使用普通用户权限，
主机依赖安装和第 12 节的根文件系统组装需要 sudo。先审阅安装内容，检查可用磁盘空间，
为工具链、内核对象、临时文件与镜像预留空间。单个未压缩开发镜像为 2 GiB。

```bash
uname -m
df -h .
git status --short --branch
cat scripts/ci-prepare-host.sh
bash scripts/ci-prepare-host.sh
```

请先安装 Git 和 CA 证书再克隆。后续使用 Bash 和系统 Python，退出
Python 虚拟环境，另为本地测试安装 GnuPG。执行以下各步骤时，
请在第一条失败的命令处停下排查，避免误用上次构建的文件。

<a id="full"></a>

## 3. 工具链与完整构建

安装脚本校验 Arm GNU Toolchain 15.2.Rel1 AArch64 归档的 SHA-256，
成功后输出编译器绝对路径。交叉编译前缀末尾需要保留连字符。
以下命令请在同一终端依次执行。

```bash
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
gcc=$(bash scripts/setup-toolchain.sh "$PWD/out/compiler")
export CROSS_COMPILE="${gcc%gcc}"
"${CROSS_COMPILE}gcc" -dumpmachine
"${CROSS_COMPILE}gcc" -dumpfullversion
export JOBS=4
export OUT="$PWD/out/build-1"
bash scripts/build-bsp.sh
(cd "$OUT" && sha256sum --check --quiet components.sha256)
```

预期目标为 `aarch64-none-linux-gnu`，编译器版本为 15.2.x。
内存不足时降低 JOBS。脚本会拒绝覆盖旧构建，再次完整编译时请换用新的
OUT 路径。重新打开终端后，可以直接复用已经装好的工具链。

```bash
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
export CROSS_COMPILE="$PWD/out/compiler/arm-gnu-toolchain-15.2.rel1-x86_64-aarch64-none-linux-gnu/bin/aarch64-none-linux-gnu-"
"${CROSS_COMPILE}gcc" --version
```

离线安装工具链时，把原始 Arm 归档的路径作为 `setup-toolchain.sh` 的第二个参数。
离线编译启动链时，将 `CORE62L_FIXTURE_CACHE` 指向存有
[开发测试输入](scripts/prepare-dev-inputs.sh) 的目录。
联网时脚本从上游获取同样的三个文件。两种方式都按固定 SHA-256 校验。
不要替换为个人或生产签名材料，不要将开发测试输入用作生产信任根，也不要上传整个输出目录。

| OUT 下的路径 | 用途 |
| --- | --- |
| `boot/bl1.bin`、`boot/bl31.bin` | TF-A 固件 |
| `boot/bl32.bin` | 从源码构建的 OP-TEE |
| `boot/tiboot3.bin`、`boot/tispl.bin`、`boot/u-boot.img` | 启动分区文件 |
| `linux/arch/arm64/boot/Image` | Linux RT 内核 |
| `linux/arch/arm64/boot/dts/ti/k3-am62l3-evm.dtb` | Core62L 设备树 |
| `linux/modules.order`、`linux/**/*.ko` | 内核模块清单及实际模块 |
| `components.sha256` | 相对于 OUT 的组件与模块校验清单 |

### 改动后需要重新编译哪些部分

| 改动 | 快速核对 | 组装新镜像前 |
| --- | --- | --- |
| 仅 Linux 设备树 | 执行第 6 节的 DTB 快速检查 | 编译完整内核和模块，再执行第 7 节 |
| 内核源码或配置 | 同时构建内核和模块 | 检查生效的配置和模块集合 |
| DDR 或启动固件 | 换新目录完整构建 | 重新核对启动文件、固件输入和内存范围 |
| Debian 文件或服务 | 重新检查原有配套组件 | 组装新镜像，重新校验并单独板测 |

<a id="firmware"></a>

## 4. 分步编译 · TF-A 与 OP-TEE

如果完整构建已通过，可以直接跳到[组件校验](#verify)。单独排查问题时，
先设置上一节的交叉编译前缀，再新建独立的分步编译目录。直至 Linux
编译完成，请保持同一终端中的 OUT、JOBS 和 CROSS_COMPILE 不变。
以下步骤与完整构建共用相同的脚本。

```bash
export OUT="$PWD/out/steps-1"
export JOBS=4
mkdir -p "$OUT"
bash scripts/prepare-dev-inputs.sh "$OUT/fixtures"
bash scripts/build-atf.sh
bash scripts/build-optee.sh
ls -l "$OUT/boot"/bl{1,31,32}.bin
```

TF-A 的 BL1 在 Linux 读取设备树前初始化 DDR。当前包装头和 DDR4
寄存器表与 1 GiB 配置绑定。更换内存规格时，仅修改 Linux 设备树不足以
适配硬件。OP-TEE 构建会检查可执行架构、入口地址和镜像大小。
后续启动文件组装还会比对 BL1、BL31 与 BL32 的实际内容。
详见[上游基线及修改说明](VENDOR_BASELINE.md)。

<a id="uboot"></a>

## 5. U-Boot、SPL 与启动分区

使用 TI U-Boot 树的 `am62lx_evm_defconfig` 作为入口。
Core62L 适配集中在 `board/ti/am62lx/` 和相关设备树中。
保留 TI 的 EVM 文件名并不代表产物可用于 TI 的原厂评估板。
继续执行分步编译。

```bash
u="$PWD/board-support/ti-u-boot-2026.01+git"
bash scripts/build-uboot.sh "$u" "$OUT/uboot" AM62L31
/usr/bin/python3 -I scripts/check-uboot.py "$OUT/uboot" AM62L31
bash scripts/build-boot.sh
ls -l "$OUT/boot"/{tiboot3.bin,tispl.bin,u-boot.img}
```

检查器会核对 SPL 与主 U-Boot 的设备树。Binman 将已校验组件和两件
固定摘要的 TI 固件组装为启动文件。缺少输入、固件摘要错误或 FIT
条目不符都会中止。更改 DDR、TF-A、OP-TEE、U-Boot 或固件后，
请在新目录重跑启动链各步，避免混用不同硬件配置的文件。

原始 SPL 和 U-Boot 分别保留在 `$OUT/uboot/spl/u-boot-spl.bin` 和
`$OUT/uboot/u-boot.bin`。FAT 分区使用 `$OUT/boot` 下的三个组装文件。
若启动中断，可根据串口最后出现的启动阶段核对下表。

| 组装文件 | 主要输入 |
| --- | --- |
| `tiboot3.bin` | BL1, TI system firmware, 板级配置和证书 |
| `tispl.bin` | BL31, BL32, SPL, TI system firmware, 板级配置和证书 |
| `u-boot.img` | U-Boot, U-Boot 设备树和 FIT 摘要 |

<a id="kernel"></a>

## 6. Linux RT、设备树与模块

内核基于 TI Linux RT 6.18.38。按顺序应用 `defconfig`、
`ti_arm64_prune.config`、`ti_rt.config`、
[hardware.config](configs/hardware.config) 和 [runtime.config](configs/runtime.config)。
脚本在 `olddefconfig` 后核对实际生效的配置。长期修改应进入对应配置片段，
这样重新生成内核配置时不会丢失。

```bash
bash scripts/build-linux.sh
dtb="$OUT/linux/arch/arm64/boot/dts/ti/k3-am62l3-evm.dtb"
/usr/bin/python3 -I scripts/check-linux.py "$dtb" AM62L31
cat "$OUT/linux/include/config/kernel.release"
wc -l "$OUT/linux/modules.order"
```

如仅修改设备树，源文件为
`board-support/ti-linux-kernel-6.18.38+git-ti-rt/arch/arm64/boot/dts/ti/k3-am62l3-evm.dts`。
可在子终端中执行下面的快速检查，原终端的完整构建路径不受影响。
仅生成 DTB 时无法组装整盘镜像。

```bash
(
  set -e
  export OUT="$PWD/out/dtb-only"
  bash scripts/build-linux.sh dtb
  /usr/bin/python3 -I scripts/check-linux.py \
    "$OUT/linux/arch/arm64/boot/dts/ti/k3-am62l3-evm.dtb" AM62L31
)
```

<a id="verify"></a>

## 7. 组件校验与排查

请将 OUT 指向一套完整组件。校验脚本会比对模块清单和实际生成的模块，
检查 U-Boot、内存范围和 Linux 设备树，并在输出目录生成相对路径的
摘要清单。带 `--quiet` 的摘要校验在成功时没有输出，请确认退出码为 0。

```bash
bash scripts/check-components.sh "$OUT"
(cd "$OUT" && sha256sum --check --quiet components.sha256)
/usr/bin/python3 -IB scripts/check_image.py --components "$OUT"
```

| 现象 | 核查方法 |
| --- | --- |
| 编译器目录或输出目录已存在 | 复用现有工具链，完整构建时换一个新目录。 |
| 目标架构不匹配 | 检查交叉编译前缀的绝对路径及末尾连字符。 |
| 开发测试输入缺失或不匹配 | 检查网络或逐个核对缓存文件与脚本中的摘要。 |
| 必需的内核选项缺失 | 检查配置片段及生成的 `linux/.config` 中对应选项的依赖。 |
| 设备树或内存不匹配 | 确认 AM62L31 目标、DDR 表、启动链和内核来自同一配置。 |
| 模块清单不一致 | 使用独立输出目录重新完成内核和模块构建。 |
| 根文件系统下载或校验失败 | 对照输入锁检查附件名、构建输入标签、大小和摘要。 |

<a id="image"></a>

## 8. Debian 13 开发镜像

[输入锁](rootfs/input.lock) 指定了 Debian 13 arm64 基础归档。
脚本会核对文件名、大小、压缩前后的摘要及软件包清单。该归档单独提供。
如果尚未取得匹配的文件，请停在组件校验阶段。不要用其他 Debian 归档
代替，也不要为了让校验通过而修改输入锁。

将 OUT 指向完整构建的组件目录，用实际路径替换下面的示例路径。
以普通用户执行，选择尚不存在的镜像输出目录。

```bash
base=/path/to/debian13-arm64-20261201T000000Z.tar.xz
img="$PWD/out/image-1"
/usr/bin/python3 -IB scripts/ci_image.py --components "$OUT" \
  --rootfs "$base" --output "$img"
/usr/bin/python3 -IB scripts/check_image.py --components "$OUT" \
  --image "$img/core62l-development.img"
xz --test "$img/core62l-development.img.xz"
sha256sum "$img/core62l-development.img.xz"
```

请将 `verified.json`、`packages.tsv` 和 `core62l-development.spdx.json`
与对应镜像一起在本地保存，记录压缩镜像的完整摘要。即使安装的文件
完全相同，重新组装后的磁盘摘要仍可能不同。不得把上一份镜像的板测结果
沿用到新镜像。

### 为板测构建带版本的候选固件

本节供版本维护者使用。另取经过审核的完整 Git 提交，在独立、干净的
工作区操作。包括 Git 忽略的生成文件在内，工作区不能有额外文件。
按前文安装 Ubuntu 依赖，准备两份锁定的原始归档，选择仓库之外的
新目录。请替换示例中的实际路径和目标版本。脚本校验并安装工具链，
从头编译全部组件并组装新镜像。启动链仍使用上游公开的开发测试输入，
仅适用于兼容硬件。申请板测前请核对器件安全类型和加载器适用性。

```bash
work="$HOME/core62l-candidate-1"
export JOBS=4
/usr/bin/python3 -IB scripts/build_candidate.py --version V1.0.0 \
  --toolchain /path/to/arm-gnu-toolchain-15.2.rel1-x86_64-aarch64-none-linux-gnu.tar.xz \
  --rootfs /path/to/debian13-arm64-20261201T000000Z.tar.xz --output "$work"
(cd "$work" && sha256sum --check candidate.sha256)
/usr/bin/python3 -IB scripts/check_image.py --components "$work/components" \
  --image "$work/image/core62l-V1.0.0.img" --candidate V1.0.0 "$(git rev-parse HEAD)"
```

候选镜像的 `/etc/core62l-release` 写入 `VERSION` 和 `SOURCE_COMMIT`，
构建后会从整盘文件反读核验。请在 `$work/image` 内保留
`core62l-V1.0.0.img.xz`、SPDX 清单、`packages.tsv` 和 `verified.json`。
构建记录中的 `hardwareBootTest` 仍为 `false`。脚本不创建标签或草稿，
不上传、签名或操作硬件。经批准建草稿时先只附同一份压缩镜像，
从草稿下载并核对摘要后再申请板测。签发必须使用实际通过板测的同一件。
禁止把开发镜像改名充当候选固件，禁止上传整个构建目录。
详见[发布流程](RELEASING.md)。

<a id="partition"></a>

## 9. SD 分区布局与写卡前核对

初始整盘镜像为 2 GiB，采用 MBR 和 512 字节扇区。
以下命令直接读取镜像文件，无需挂载或写入设备。

```bash
sfdisk --list "$img/core62l-development.img"
```

| 区域 | 起始扇区 | 初始大小 | 内容 |
| --- | ---: | ---: | --- |
| 保留区 | 0 | 1 MiB | MBR 和对齐空间 |
| BOOT · FAT32 | 2,048 | 64 MiB | `tiboot3.bin`、`tispl.bin`、`u-boot.img`、`sysconfig.txt` |
| rootfs · ext4 | 133,120 | 1,983 MiB | `/boot/Image`、`/boot/dtb/ti/k3-am62l3-evm.dtb`、模块及用户空间 |

BOOT 分区挂载到 `/boot/firmware`。首次启动服务可能扩展根分区，
请使用独占的整张卡。开发镜像尚未完成硬件验收，严禁将它或中间组件
直接写入设备。获得正式版本后，请按该版本的说明核对适用硬件、
签名和摘要，再执行获准的写卡步骤。

### 硬件配置速查

可对照 [Linux 板级设备树](board-support/ti-linux-kernel-6.18.38+git-ti-rt/arch/arm64/boot/dts/ti/k3-am62l3-evm.dts)
与 [U-Boot 环境](board-support/ti-u-boot-2026.01+git/board/ti/am62lx/am62lx.env)
查看下列编译配置。连接设备前仍需核实底板版本与实际端口对应关系。

| 项目 | 配置 |
| --- | --- |
| 设备型号 | `InHand Core62L on Core62L-EVM` |
| DDR4 | 单段 1 GiB，起始地址 `0x80000000`，长度 `0x40000000` |
| 存储 | `mmc0` 为 eMMC，`mmc1` 为 SD。U-Boot 默认从 `1:2` 的 `/boot` 读取内核。 |
| 控制台 | UART0，`ttyS0`，115200 8N1 |
| 网络 | `ethernet0`、`ethernet1` 分别对应 CPSW 端口 1 和 2。 |
| CAN | `can0`、`can1` 分别对应 MCAN0 和 MCAN2。 |

<a id="board"></a>

## 10. 首次启动与板级验证

### 串口登记和网络

首次启动服务会检查板型与 SD 布局，再将第二分区扩至卡尾，请使用独占的
SD 卡。通过 115200 8N1 串口完成登记，默认用户名为 `debian`，无默认口令。
[首次登记配置](rootfs/sysconfig.txt) 仅支持 `user_name`、`user_password`
和 `user_ssh_key`。FAT 分区以明文存储配置，删除文件无法保证彻底清除。
建议从串口设置口令，远程登录前先在本地核实 SSH 主机指纹。

登记完成后第一网口使用 IPv4 DHCP，第二网口预设直连地址
`192.168.4.100/24`，无默认路由。系统包含 Avahi。端口对应、硬件身份、
扩容与网络恢复均需在预定的底板版本上验证。

### 开发工具

系统包含 Python 3、pip、venv、串口、CAN、GPIO 绑定和 Docker 客户端与引擎。
登记后启用本地 Docker 套接字，客户端请求按需启动 Docker 和 containerd。
首个管理员默认不加入 docker 组。容器和网桥仍需上板验证。

### 登记阶段的看门狗

系统管理器在等待串口设置口令时也会请求 30 秒运行期看门狗，
重启第二阶段不请求看门狗超时。使用 systemd 默认看门狗设备，
需实测驱动归属、启动加载器交接、外部复位时间和休眠期间行为。

### 模块身份

主 U-Boot 从 eMMC 的 boot0、boot1 顺序选取第一份完整有效的记录，
将序列号和两个网口地址通过设备树传给 Linux，并恢复之前的硬件分区。
恢复失败会停止启动。记录可读但没有有效身份时，保留设备树原值并安静跳过。
两份记录均无法读取时仍会给出诊断。U-Boot 关闭网络初始化，Linux 在 EVM 上初始化两个网口。
板级代码不写入身份，也不将身份保存到环境变量。获准测试后在本地与生产记录
逐项核对，报告中只记录通过与否，不公开原始身份和地址。

### 获准板测后的核对

在获准的板卡上完成首次登记后，可通过下面的只读命令核对运行系统。
输出仅在本机查看，避免公开原始地址、身份和日志。服务显示运行中，
仍需分别验证实际接口、外设和看门狗行为。

```bash
uname -r
tr -d '\0' </proc/device-tree/model
findmnt /
findmnt /boot/firmware
systemctl --failed
systemctl is-active docker.socket
python3 --version
```

建议分别核实根分区挂载和扩容、串口接管、DHCP 与直连口，再核对
看门狗接管、受控重启后的连接恢复，以及容器的实际行为。
仓库内的静态检查和构建测试不能替代这些实测。

<a id="ci"></a>

## 11. 本地检查、GitHub Actions 与正式发布

提交 PR 前请在主机上运行策略测试，并查看中英文预览。
测试使用临时 Git 仓库和模拟输入。请先安装 [CI](.github/workflows/ci.yml)
列出的测试依赖。

```bash
/usr/bin/python3 -B -m unittest discover -s tests -v
/usr/bin/python3 -B scripts/changelog.py --preview --ref HEAD --output out/notes
cat out/notes/CHANGELOG.en.md
cat out/notes/CHANGELOG.zh.md
```

| 触发方式 | 运行内容与边界 |
| --- | --- |
| [PR 或主分支更新](.github/workflows/ci.yml) | `commit-message` 运行测试并检查标题，`validate-release` 生成双语预览，`build-bsp` 编译组件并上传摘要。 |
| 手动运行 CI 并选择 `build_image` | 需要输入锁指定的 Debian 构建附件。校验完成后不上传磁盘镜像。 |
| [批准的附注版本标签](.github/workflows/release.yml) | 核验源提交及操作人，生成中英文变更记录。 |
| [待发布草稿](.github/workflows/publish-validated.yml) | 默认只读核验。显式选择发布后，重新核对同一份草稿及全部证据，通过后才公开。 |

发布流程会检查标签和提交、附件集合、离线签名、镜像 SHA-256、
发行清单、板测记录和变更说明。输入要求及核验顺序见
[发布流程](RELEASING.md)。签名密钥应始终离线保管。
CI 通过本身不能作为发布授权。

另见[参与开发](CONTRIBUTING.md)、[安全问题反馈](SECURITY.md)、
[TI 上游基线](VENDOR_BASELINE.md)和[第三方许可](THIRD-PARTY-NOTICES.md)。

<a id="ab"></a>

## 12. Core62L-EVM 的 A/B 固件与安全配置

这条路线适用于 AM62L31、1 GiB DDR4、8 GB eMMC。第 3–10 节描述独立的 SD 开发系统。
**SDFLASH 会清除并重写 eMMC 用户区**。它与旧 SD 启动盘用途不同。旧分区格式不能直接
安装本节的 OTA。以下操作仅生成并检查普通文件，不需要连接开发板。

### 从源码构建三类文件

先按第 2 节安装主机依赖，按第 3 节准备工具链。还需要 Python 3.11+、OpenSSL、
`erofs-utils`、`cryptsetup-bin`（含 `veritysetup`）、`gdisk`、`mtools`、`dosfstools`、
`cpio`、`lz4`、`zstd`、`xz-utils`、`squashfs-tools` 和支持 verity 的主机 RAUC
（验证版本 1.13，可用 `RAUC` 指定可执行文件）。组装 EROFS 时脚本通过 sudo 保留文件属主和权限。

准备可信的 Debian 13 ARM64 基础归档。当前摘要在 [base.sha256](filesystem/debian/base.sha256)，
仓库不包含该归档。构建前先离线核对归档来源和摘要。需要自制基础包时，
可审阅 [软件包清单](filesystem/debian/packages.list) 和 [生成脚本](filesystem/debian/build.sh)，
在有网络、已装 `mmdebstrap` 且已注册 AArch64 QEMU binfmt 的隔离主机上运行
`sudo bash filesystem/debian/build.sh "$HOME/core62l-inputs/new-base.tar.zst"`。
软件源会变化。独立检查新归档的账号、权限、固件、依赖和再分发许可，再明确更新本地摘要锁和 BASE。
不要为解决摘要不匹配而跳过校验。

从仓库根目录执行。`Vx.y.z-devN` 开发构建在未设置 `KEYS` 时使用 TI 公开的
`custMpk` 开发密钥和证书，覆盖启动链、系统 FIT、SD 安装器 FIT 及 RAUC。
首次构建按第 3 节的摘要锁准备上游测试输入，离线使用 `CORE62L_FIXTURE_CACHE`。
开发档位于 `${XDG_CACHE_HOME:-$HOME/.cache}/core62l/ti-dev`，OP-TEE 可信应用使用独立密钥。
**公开开发私钥无法证明固件来自可信发布方。仅限隔离开发环境，禁止用于生产、发布或烧熔丝。**
新路径的父目录应已存在，路径中不要有空格。

```bash
export PATH="/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
export CROSS_COMPILE="$PWD/out/compiler/arm-gnu-toolchain-15.2.rel1-x86_64-aarch64-none-linux-gnu/bin/aarch64-none-linux-gnu-"
export BASE="$HOME/core62l-inputs/base.tar.zst"
unset KEYS
export OUT="$HOME/core62l-build-01"
export VER=V1.1.0-dev6 JOBS=4
unset BUILD_DIR FACTORY_RECORD POLICY SDFLASH_LEGACY_PREFIX
bash scripts/build-ab.sh
(cd "$OUT/build/package/images" && sha256sum -c SHA256SUMS)
```

| 文件名中的标识 | 用途与检查点 |
| --- | --- |
| `BURN-*.img` | eMMC 用户区初始镜像，包含启动器、双份环境、A 槽 FIT 与带哈希树的 EROFS。初始 GPT 只有 loader，首次启动时由 U-Boot 展开。 |
| `SDFLASH-*.img.xz` | SD 安装盘。从 1.1.2 起，A/B 启动器从 eMMC 或 SD 启动时均会检查刷机卡。安装用 initramfs 校验核心板设备树、启动标志、目标介质、容量及压缩载荷，校验回读结果后最后写盘头。 |
| `Core62L-*.raucb` | RAUC verity 升级包，供同产品 A/B 系统使用。写非活动系统槽，独立判断是否需要更新共享启动器。 |

`SHA256SUMS` 用于核对文件传输。完整流程还检查初始 GPT、双份环境 CRC、启动证书、
SPL 与内核及安装器 FIT 签名、dm-verity、RAUC 签名及实际解包内容。安装盘内的 BURN
和独立 BURN 必须逐字节一致，OTA 内的启动器、FIT 和根文件系统也必须与 BURN 一致。
`PENDING-VALIDATION.txt` 表示仍待板测。示例版本号和测试密钥只用于本地验证，禁止用于量产或发布。

### 在 EVM 上核对两种启动路径

**安装器会自动清除并重写 eMMC 用户区。** 先备份需要保留的数据，确认可以清除后再操作。
刷机由**本次实际运行的 U-Boot** 决定。各版本的 A/B 固件均强制校验安装器 FIT。
刷机卡可重装同一版本或旧版本，RAUC 的版本限制只适用于 OTA。请妥善保管旧卡。

#### 已安装 1.1.2 或更新的 A/B 启动器

1. 开发和量产配置均默认检查刷机卡。保持 eMMC 启动设置，断电插卡后上电。
   串口先显示 `startup: boot medium eMMC (mmc0)`，检测到卡时显示
   `startup: checking SD for flasher.itb`。找到文件时显示 `SDFLASH card; starting the flasher`。
   这行只表示开始尝试，随后还要检查签名及载荷。
2. 无卡或普通数据卡继续启动 eMMC。U-Boot 拒绝刷机卡时会显示
   `SDFLASH card not used` 并尝试 eMMC。若 eMMC 启动失败，先复查安装器，再尝试签名的 SD 救援系统。
   由 ROM 直接从 SD 启动时，安装器被拒绝就停止，避免将该卡当作系统盘。
3. 写入和校验期间保持供电。等到 `done:` 和 `written to the eMMC` 出现，核对版本后
   拔卡，系统会自动重启。若改过跳线，按下方步骤先断电再恢复。

#### 从 1.1.0 或 1.1.1 首次迁移

这两版从 eMMC 启动时跳过刷机卡。只换卡上的引导文件无法改变板内启动器。
以下步骤仅适用于默认从 eMMC 启动、J10 为 2×20 排针的 Core62L-EVM V1.0。
若底板版本、排针或 1 脚标记不符，请先核对对应底板原理图。

1. 完全断电。从 J10 的 1、2 脚一端数，第 15 对是 **29–30**。用跳帽横跨这一对
   （BOOTMODE[9] 置 1），保留其余跳线，插入新版 SDFLASH 卡再上电。
2. 串口应出现新版启动器、`Trying to boot from MMC2`、`startup: boot medium SD card (mmc1)`
   和 `SDFLASH card; starting the flasher`。若看到旧版和 `MMC1`，先核对启动选择。
3. 等到 `done:` 和 `written to the eMMC` 后，先断电，再拔卡并恢复原跳线。
   重新上电，核对 `startup: boot medium eMMC (mmc0)` 和新版本。

SDFLASH 采用 `conf-core`，串口型号应为 `InHand Core62L (core only)`，只使用刷机所需的核心板资源。
安装完成并拔卡后，系统由 `conf-evm` 加载完整底板设备树，型号应为 `InHand Core62L on Core62L-EVM`。
两者共用 [核心板配置](board-support/ti-linux-kernel-6.18.38+git-ti-rt/arch/arm64/boot/dts/ti/k3-am62l3-core62l.dtsi)。
RT 内核关闭 CPU 空闲管理时不会注册相应的 PSCI 父电源域，两种启动都不应出现
`failed to get parent domain` 或 `rolling back child map`。

默认只接受一个独立的 `som.flasher=1` 参数。若旧启动器报 `installer boot required`，
先核对串口中的 `Kernel command line`。确需迁移且已批准清除 eMMC 时，可仅对本次构建指定
`SDFLASH_LEGACY_PREFIX`（旧标志中 `.flasher=1` 前的名称）。安装器把该完整参数的
SHA-256 放入签名的 initramfs。缺失、重复、冲突或未知标志会终止安装。
**旧启动器可能在插卡上电后直接擦写 eMMC，没有二次提示。** 迁移后取消此变量。

若完整系统报告 RTC 低压，先核对 `cat /sys/class/rtc/rtc0/hctosys`、`date -u`
和 `chronyc tracking`。低压、无效或早于构建时间的 RTC 不作为可信审计时源。
网络校时后断电重启再核对走时，若仍报低压，检查 RTC 备用供电。

### 调整策略与替换密钥

编辑 [security.toml](configs/security.toml) 或通过 `POLICY` 指向本地副本。
可调整 SSH 口令登录、密码长度与字符种类、失败锁定、访问审计、OTA 防降级和量产开关。
防降级取当前运行固件的策略，`current` 禁止安装旧版，`minimum` 使用指定下限，
`none` 关闭版本限制。试启失败回退仍然可用。关闭 SSH 口令前先确认串口及公钥登录可用。
策略和 RAUC 信任库随系统 initramfs 一起签名。

客户构建显式设置 `KEYS` 为仓外凭据目录，按下表准备独立密钥，再执行
`python3 -IB scripts/sdk-security.py check --keys "$KEYS"`。指定目录缺失或校验失败会停止构建。
不要把 TI 测试公钥混入客户信任库。换钥回归可用 `init-test` 创建独立的 30 天测试证书。
需要单独准备 TI 开发档时执行 `python3 -IB scripts/sdk-security.py init-dev --keys "$KEYS"`，
可加 `--ta-public FILE` 沿用现有 BL32 的 TA 公钥。此档的 FIT 文件名为 `fit/custMpk.key` 和
`fit/custMpk.crt`，目录含 `TI-DEVELOPMENT` 与 `TEST-ONLY` 标记。

| KEYS 下的相对路径 | 用途和替换要求 |
| --- | --- |
| `boot/custMpk.key`、`boot/custMpk.crt` | TI 启动链和 SPL。RSA-4096，指数 65537，配对的 PEM 私钥与 X.509 证书。 |
| `fit/core62l.key`、`fit/core62l.crt` | 系统及安装器 FIT。使用另一对相同规格的密钥与证书。 |
| `optee/ta-public.pem` | OP-TEE 验证可信应用的独立公钥，OpenSSL 输出的 PEM，RSA-3072 或 4096，指数 65537。编译 BL32 只用公钥。 |
| `ota/signer.key`、`ota/signer.crt`、`ota/keyring.pem` | RAUC 签名密钥及证书，信任库只放用于验证的 PEM 证书。 |
| `release/signer.txt`、`release/core62l.gpg` | 可选的发布签名指纹及公开 GPG 密钥环。正式签名私钥留在独立签名环境。 |

不同用途使用独立密钥。使用权限为 0700 的凭据目录，签名私钥设为 0600 或 0400。
本地签名工具需能非交互读取私钥。不要上传凭据目录、工厂数据或整个输出树。
设备 SSH 主机密钥在首次登记时逐台生成，
管理员公钥由管理员管理。TI 提供的固件与芯片已固化的信任根不随 KEYS 更换。

仅调整策略、根文件系统或重新签包且编译输入未变时，可复用同一 OUT，换用新目录。

```bash
export BUILD_DIR="$HOME/core62l-images-02"
export POLICY="$PWD/configs/security.toml"
bash scripts/build-ab.sh images
(cd "$BUILD_DIR/package/images" && sha256sum -c SHA256SUMS)
```

变更 OP-TEE 公钥、启动器版本、量产支持、内核或布局后，换新 OUT 完整构建。
切换整套凭据时使用新 KEYS 和新 OUT，先运行 `check`。可用
`python3 -IB scripts/sdk-security.py export-release-trust --keys "$KEYS" --output "$HOME/core62l-public-01"`
导出供复核的发布公钥与指纹。发布审批和签发仍按 [发布流程](RELEASING.md) 进行。

**存量设备换钥需要过渡方案。** RAUC 可先用旧证书签发同时信任新旧证书的过渡版本，
验证新签名及回退后再移除旧信任。单份 loader 同时验证两个槽，常规 OTA 会拒绝
FIT 公钥不一致的包。已锁定芯片不能通过修改文件更换启动根密钥。
共享启动器按 `LOADER_VERSION` 单独比较，同密钥同版本或旧版跳过，
升级启动器需提高该版本并另外验证断电恢复。

### 系统布局、首启与 Linux 命令

[layout.toml](layout/layout.toml) 定义 loader 和两套 32 MiB boot、384 MiB rootfs，
审计与持久化分区各 32 MiB，余下空间给 userdata。系统 initramfs 校验 dm-verity，
将签名策略与只读根文件系统叠加到可写用户层。出厂从已确认的 A 启动，B 留空。

#### 首次串口登录

经授权使用 SD 刷机时，等串口显示 `done`，拔卡后从 eMMC 启动。
串口为 UART0，115200 8N1。全新镜像未提供账号配置文件时，在 `login:` 输入 `debian`，
然后设置并确认新密码，至少 12 个字符、包含至少三类字符。没有共享初始密码。
首次登录提示由本机登记程序提供。密码留空、Ctrl+C 或 Ctrl+D 都可返回登录提示。
登记完成前 SSH 和常规会话保持关闭。完成后自动重启，用刚设置的密码登录。root 保持锁定。

计时请用同一外部时钟记录上电和串口首次可交互提示，分别记录首次设置与日常冷启动。
上电至登录目标为 20 秒，仍需实测。内核时间戳不包含 ROM 和引导程序阶段。
保留内核消息和服务状态行，PID 1 日志级别为 notice，其 INFO 消息也不会保存在 journal 中。
串口登录可与网络和外设初始化并行。可选触屏初次识别两次均无应答时跳过，
接屏时仍需验证触摸输入。无线法规库使用上游签名，检查 cfg80211 无验签告警。

主网口 DHCP，
直连口静态地址 `192.168.4.100/24`，使用 NetworkManager。
以下为板测时的只读命令，安全策略和升级均可通过 SDK 及 Linux 工具管理，无需额外管理程序。

```bash
sudo core62lctl status
sudo core62lctl security
sudo core62lctl audit
sudo core62lctl efuse show
nmcli device status
mmcli -L
bluetoothctl show
```

无线检查覆盖 RTL8821CS 的 SDIO Wi-Fi、UART 蓝牙和三份固件，以及 EC200M/S 和
EC200G 的 USB 串口与 PPP 支持。驱动和工具齐备后，仍应实测联网、蓝牙配对和蜂窝拨号。
审计日志位于 `/audit/som.log`，同时写入 journal，按 1 MiB 轮转，含当前文件保留 16 份。
记录启动、升级、试启、回退、校验异常和访问事件，sudo 命令参数会被隐藏。

经授权的升级测试用 `sudo core62lctl update /path/to/approved.raucb`，会写入设备。
安装成功后需单独重启。核对 `rauc status`、版本、活动槽、健康确认及审计日志。
只有登记完成、当前槽与活动槽相符、挂载正常且 dm-verity 健康才确认。
连续三次试启未确认后，下一次启动回退至可用旧槽。共享启动器与用户数据不随槽回退。

### 可选的工厂锁定

默认 `[provision].enabled = false`，U-Boot 不编入烧写功能，`EFUSE_REQ=0`。
工厂流程需要单独审批、全量编译的量产配置、非测试凭据和外置 `FACTORY_RECORD`。
只接受经审核且与启动签名公钥匹配的 TI 数据。申请随固件交付，系统健康确认后核对
活动槽、设备类型和记录摘要，U-Boot 再核验后才可能执行。锁定不可逆。
没有独立的日常烧写命令。先在专用样板核对供电、复位、芯片类型及恢复路径。
当前开发构建未验证实板启动、eMMC 擦写、OTA 断电恢复或工厂锁定。
