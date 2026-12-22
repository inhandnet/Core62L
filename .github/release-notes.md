> **Warning:** Starting the board with the SDFLASH card erases the eMMC user area without a prompt. Back up your data first.

> **Signing key:** These images use the public TI `custMpk` development key. Use them for evaluation and development. Set your own keys before shipping a product.

> **Validation:** GitHub Actions built and checked these files. The board test result is added below when it is available.

| File | Use |
| --- | --- |
| `Core62L-SDFLASH-*.img.xz` | Write to an SD card to install the eMMC |
| `Core62L-BURN-*.img.xz` | eMMC user area image. Decompress before use. |
| `Core62L-@VERSION@.raucb` | Update for a system that already uses this A/B layout |
| `Core62L-@VERSION@-packages.tsv` | Debian packages and source versions |
| `release.json`, `SHA256SUMS` | Release metadata and checksums |

[Flashing](https://github.com/inhandnet/Core62L/blob/@VERSION@/README.md#5-building-and-flashing-firmware) · [First login](https://github.com/inhandnet/Core62L/blob/@VERSION@/README.md#7-first-boot-and-login) · [Debian source packages](https://snapshot.debian.org/)

<details>
<summary>中文说明</summary>

**警告：** 插着 SDFLASH 卡上电会直接清除 eMMC 用户区，没有二次确认，请先备份数据。

**签名密钥：** 镜像使用 TI 公开的 `custMpk` 开发密钥签名，用于评估和开发。产品出货前请换成自己的密钥。

**验证：** 文件由 GitHub Actions 构建并自动检查。板测完成后，结果会补充在下方。

[烧录步骤](https://github.com/inhandnet/Core62L/blob/@VERSION@/README_ZH.md#5-构建与烧录固件) · [首次登录](https://github.com/inhandnet/Core62L/blob/@VERSION@/README_ZH.md#7-首次启动与登录)

</details>
