// SPDX-License-Identifier: GPL-2.0+
/*
 * Core62L EVM boot-medium and signed FIT hooks.
 * Copyright (C) 2026 Beijing InHand Networks Technology Co., Ltd.
 */
#include <command.h>
#include <fuse.h>
#include <dm.h>
#include <env.h>
#include <fdt_support.h>
#include <fs.h>
#include <i2c.h>
#include <malloc.h>
#include <memalign.h>
#include <mmc.h>
#include <part.h>
#include <sdhci.h>
#include <spl.h>
#include <u-boot/sha512.h>
#include <asm/global_data.h>
#include <asm/unaligned.h>
#include <asm/arch/hardware.h>
#include <dm/device-internal.h>
#include <dm/ofnode.h>
#include <dm/uclass.h>
#include <linux/delay.h>
#include <linux/err.h>
#include <linux/sizes.h>
#include <u-boot/crc.h>
#include "../../../arch/arm/mach-k3/common.h"
#include "som-startup.h"

int bsp_boot_device(void)
{
	switch (get_boot_device()) {
	case BOOT_DEVICE_MMC1:
		return 0;
	case BOOT_DEVICE_MMC2:
		return 1;
	default:
		return -ENODEV;
	}
}

bool bsp_sd_card_inserted(void)
{
	struct mmc *mmc = find_mmc_device(1);
	struct sdhci_host *host;

	if (!mmc || device_probe(mmc->dev))
		return false;
	host = mmc->priv;
	return host && (sdhci_readl(host, SDHCI_PRESENT_STATE) & SDHCI_CARD_DETECT_PIN_LEVEL);
}

enum som_device_type bsp_device_type(void)
{
	switch (get_device_type()) {
	case K3_DEVICE_TYPE_HS_FS:
		return SOM_DEV_HS_FS;
	case K3_DEVICE_TYPE_HS_SE:
		return SOM_DEV_HS_SE;
	default:
		return SOM_DEV_UNKNOWN;
	}
}

const char *bsp_console_args(void)
{
	return "console=ttyS0,115200n8";
}

ulong bsp_fit_load_addr(void)
{
	return 0x85000000UL;
}

ulong bsp_fit_max_size(void)
{
	return SZ_64M;
}

#ifdef CONFIG_CORE62L_PROVISION
#define EFUSE_ADDR 0x82000000UL
#define EFUSE_MAX_SIZE (SZ_4K * 3)
/* ---- TI keywriter-lite validation (TI K3 specific) ---------------------- */

static const u8 *keywriter_smpkh(const u8 *blob, size_t length)
{
	u32 command = get_unaligned_le32(blob + 16);
	u32 payload = get_unaligned_le16(blob + 10);
	const u8 *field;
	u8 digest[SHA512_SUM_LEN];

	if (get_unaligned_le32(blob) != 1 || get_unaligned_le32(blob + 4) != 0x9045 ||
	    get_unaligned_le16(blob + 8) != 0x9012 || blob[12] || blob[13] != 1 ||
	    length != 8 + 20 + payload + 64)
		return NULL;
	/* Conversion requires SMPKH: accept whole-payload or SMPKH-only modes. */
	if ((command <= 1 && payload != 544) || (command == 2 && payload != 80) ||
	    command > 2)
		return NULL;
	field = blob + 28 + (command == 2 ? 0 : 20);
	if (get_unaligned_le32(field) != 0x1234 || field[4] != 0x5a)
		return NULL;
	sha512_csum_wd(blob + 8, 20 + payload, digest, CHUNKSZ_SHA512);
	if (memcmp(digest, blob + 28 + payload, sizeof(digest)))
		return NULL;
	return field + 8;
}

/* One DER element at p, inside [p, end): tag, header and content length. */
static int der_element(const u8 *p, const u8 *end, u8 *tag, size_t *hdr,
		       size_t *len)
{
	size_t i, n;

	if (end - p < 2)
		return -EBADMSG;
	*tag = p[0];
	*len = p[1];
	*hdr = 2;
	if (p[1] & 0x80) {
		n = p[1] & 0x7f;
		if (n < 1 || n > 2 || (size_t)(end - p) < 2 + n)
			return -EBADMSG;
		for (*len = 0, i = 0; i < n; i++)
			*len = *len << 8 | p[2 + i];
		*hdr = 2 + n;
	}
	return (size_t)(end - p) < *hdr + *len ? -EBADMSG : 0;
}

/*
 * SHA-512 of the SubjectPublicKeyInfo of an X.509 certificate, hashed as it
 * is encoded there (DER): the SMPKH value that TI's keywriter writes and the
 * ROM compares once the device is locked.
 */
static int cert_spki_hash(const u8 *cert, size_t size, u8 digest[SHA512_SUM_LEN])
{
	const u8 *p = cert, *end = cert + size;
	size_t hdr, len;
	u8 tag;
	int i;

	/* Certificate and tbsCertificate are SEQUENCEs: step into both */
	for (i = 0; i < 2; i++) {
		if (der_element(p, end, &tag, &hdr, &len) || tag != 0x30)
			return -EBADMSG;
		end = p + hdr + len;
		p += hdr;
	}
	/* [0] version (optional), serialNumber, signature, issuer, validity, subject */
	for (i = 0; i < 6; i++) {
		if (der_element(p, end, &tag, &hdr, &len))
			return -EBADMSG;
		if (i == 0 && tag != 0xa0)
			continue;			/* no version field */
		p += hdr + len;
	}
	if (der_element(p, end, &tag, &hdr, &len) || tag != 0x30)
		return -EBADMSG;
	sha512_csum_wd(p, hdr + len, digest, CHUNKSZ_SHA512);
	return 0;
}

static int loader_key_hash(struct blk_desc *desc, u8 digest[SHA512_SUM_LEN])
{
	struct disk_partition part;
	u8 *buf;
	loff_t actual;
	size_t cert_size;
	int ret, number;

	number = part_get_info_by_name(desc, "loader", &part);
	if (number < 0)
		return number;
	buf = malloc_cache_aligned(SZ_4K);
	if (!buf)
		return -ENOMEM;
	ret = fs_set_blk_dev_with_part(desc, number);
	if (!ret)
		ret = fs_read("tiboot3.bin", (ulong)buf, 0, SZ_4K, &actual);
	if (ret)
		goto out;
	/* TI ROM's certificate is a DER SEQUENCE, currently about 2 KiB. */
	ret = -EBADMSG;
	if (actual < 4 || buf[0] != 0x30 || buf[1] != 0x82)
		goto out;
	cert_size = 4 + get_unaligned_be16(buf + 2);
	if (cert_size <= actual)
		ret = cert_spki_hash(buf, cert_size, digest);
 out:
	free(buf);
	return ret;
}

/*
 * SHA-512 of the TI default custMpk (arch/arm/mach-k3/keys/custMpk.pem), which
 * signs the default firmware. Its private key is public: a device locked to it
 * would accept anyone's loader, for ever.
 */
static const u8 ti_default_smpkh[SHA512_SUM_LEN] = {
	0x1f, 0x60, 0x02, 0xb0, 0x7c, 0xd9, 0xb0, 0xb7,
	0xc4, 0x7d, 0x9c, 0xa8, 0xd1, 0xaa, 0xe5, 0x7b,
	0x8e, 0x87, 0x84, 0xa1, 0x2f, 0x63, 0x6b, 0x2b,
	0x76, 0x0d, 0x7d, 0x98, 0xa1, 0x8f, 0x18, 0x97,
	0x60, 0xdf, 0xd0, 0xf2, 0x3e, 0x2b, 0x0c, 0xb1,
	0x0e, 0xc7, 0xed, 0xc7, 0xc6, 0xed, 0xac, 0x3d,
	0x9b, 0xdf, 0xef, 0xe0, 0xed, 0xdc, 0x3f, 0xff,
	0x7f, 0xe9, 0xad, 0x87, 0x51, 0x95, 0x52, 0x7d,
};

enum som_efuse_result bsp_efuse_check(struct blk_desc *desc, const u8 *blob,
				      size_t length, u8 key[SHA512_SUM_LEN])
{
	const u8 *smpkh = keywriter_smpkh(blob, length);

	if (!smpkh)
		return SOM_EFUSE_BAD_DATA;
	if (loader_key_hash(desc, key) || memcmp(key, smpkh, SHA512_SUM_LEN))
		return SOM_EFUSE_KEY_MISMATCH;
	if (!memcmp(key, ti_default_smpkh, SHA512_SUM_LEN))
		return SOM_EFUSE_DEFAULT_KEY;
	return SOM_EFUSE_OK;
}

/* ---- PMIC (TPS6521402) and VPP ---------------------------------------- */

static struct gpio_desc vpp;
static struct udevice *pmic_dev;

int bsp_efuse_hw_ready(void)
{
	ofnode node = ofnode_parse_phandle(ofnode_path("/config"), "som,pmic", 0);
	struct udevice *bus;
	int ret;

	if (!ofnode_valid(node))
		return -ENODEV;
	ret = uclass_get_device_by_ofnode(UCLASS_I2C, ofnode_get_parent(node), &bus);
	if (ret)
		return ret;
	ret = i2c_get_chip(bus, ofnode_read_u32_default(node, "reg", 0x30), 1, &pmic_dev);
	if (ret)
		return ret;
	if (dm_i2c_reg_read(pmic_dev, 0x29) < 0)
		return -EIO;
	memset(&vpp, 0, sizeof(vpp));
	return gpio_request_by_name_nodev(ofnode_path("/config"), "som,vpp-gpios",
					  0, &vpp, GPIOD_IS_OUT);
}

int bsp_efuse_burn(const u8 *blob, size_t length)
{
	int ret;

	memset((void *)EFUSE_ADDR, 0, EFUSE_MAX_SIZE);
	memcpy((void *)EFUSE_ADDR, blob, length);
	flush_dcache_range(EFUSE_ADDR, EFUSE_ADDR + EFUSE_MAX_SIZE);
	ret = dm_gpio_set_value(&vpp, 1);
	if (!ret) {
		mdelay(1);
		ret = fuse_writebuff(EFUSE_ADDR);
	}
	if (dm_gpio_set_value(&vpp, 0)) {
		puts("startup: cannot disable VPP; waiting for reset\n");
		for (;;)
			udelay(1000);
	}
	return ret;
}

void bsp_efuse_hw_release(void)
{
	if (dm_gpio_is_valid(&vpp))
		dm_gpio_free(NULL, &vpp);
}

int bsp_pmic_cold_reset(void)
{
	int value = dm_i2c_reg_read(pmic_dev, 0x29);
	int ret;

	if (value < 0)
		return value;
	ret = dm_i2c_reg_write(pmic_dev, 0x29, value | BIT(2));
	if (ret)
		return ret;
	mdelay(250);
	return -ETIMEDOUT; /* Successful cold reset cannot return. */
}

#endif

static int do_startup(struct cmd_tbl *cmdtp, int flag, int argc,
		      char *const argv[])
{
	return startup_boot();
}

U_BOOT_CMD(startup, 1, 0, do_startup,
	   "boot a signed A/B slot", "");
