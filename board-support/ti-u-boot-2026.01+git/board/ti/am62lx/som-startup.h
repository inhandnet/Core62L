/* SPDX-License-Identifier: GPL-2.0+ */
/*
 * Core62L A/B and optional factory provisioning.
 * Copyright (C) 2026 Beijing InHand Networks Technology Co., Ltd.
 */
#ifndef _SOM_STARTUP_H
#define _SOM_STARTUP_H

#include <linux/types.h>
#include <u-boot/sha512.h>

struct blk_desc;

/* 设备类型（bsp_device_type 返回；公共代码映射为内核参数字符串） */
enum som_device_type { SOM_DEV_HS_FS, SOM_DEV_HS_SE, SOM_DEV_UNKNOWN };

/* eFuse 校验结果（bsp_efuse_check 返回） */
enum som_efuse_result {
	SOM_EFUSE_OK = 0,
	SOM_EFUSE_BAD_DATA,
	SOM_EFUSE_KEY_MISMATCH,
	SOM_EFUSE_DEFAULT_KEY,
};

/* ---- BSP 钩子（板级文件实现） ------------------------------------------ */

/* ROM 启动介质：0 = eMMC，1 = SD，负值 = 不可知 */
int bsp_boot_device(void);
/* SD 卡在位（卡检测脚原始电平，不等待去抖） */
bool bsp_sd_card_inserted(void);
/* 芯片安全状态 */
enum som_device_type bsp_device_type(void);
/* 内核命令行的 console 参数，如 "console=ttyS0,115200n8" */
const char *bsp_console_args(void);
/* FIT 装载地址与大小上限（产品 DRAM 映射内） */
ulong bsp_fit_load_addr(void);
ulong bsp_fit_max_size(void);

/* eFuse：硬件就绪检查（PMIC 可达、VPP GPIO 可申请）、烧写、释放、冷复位 */
int bsp_efuse_hw_ready(void);
int bsp_efuse_burn(const u8 *blob, size_t length);
void bsp_efuse_hw_release(void);
int bsp_pmic_cold_reset(void);
/* 校验 keywriter 数据与运行中 loader 的签名公钥，拒绝 TI 默认密钥；
 * 返回 SOM_EFUSE_OK 并带出公钥哈希，或对应的结果枚举。 */
enum som_efuse_result bsp_efuse_check(struct blk_desc *desc, const u8 *blob,
				      size_t length, u8 key[SHA512_SUM_LEN]);

/* ---- 公共流程（uboot/som-startup.c） ------------------------------- */
int startup_boot(void);

#endif /* _SOM_STARTUP_H */
