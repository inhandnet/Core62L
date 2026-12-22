// SPDX-License-Identifier: GPL-2.0+
/* Read a complete module identity without exporting provisioning data. */
#include <asm/unaligned.h>
#include <linux/errno.h>
#include <linux/libfdt.h>
#include <memalign.h>
#include <mmc.h>
#include <net-common.h>
#include <stdio.h>
#include <u-boot/crc.h>
#include "identity.h"

#define RECORD_BYTES 8192
#define SECTOR_BYTES 512

struct module_identity {
	char serial[64];
	u8 mac[2][6];
};

static struct module_identity identity;

static bool read_pair(const char *text, u8 mac[2][6])
{
	int port, byte;

	if (strlen(text) != 35 || text[17] != '-')
		return false;
	for (port = 0; port < 2; port++) {
		for (byte = 0; byte < 6; byte++) {
			const char *octet = text + 18 * port + 3 * byte;

			if ((byte < 5 && octet[2] != ':') ||
			    hex2bin(&mac[port][byte], octet, 1))
				return false;
		}
		if (!is_valid_ethaddr(mac[port]))
			return false;
	}

	return memcmp(mac[0], mac[1], 6) != 0;
}

/* Little-endian CRC followed by NUL-delimited fields and an empty field. */
static bool decode_record(const u8 *record)
{
	struct module_identity next = {};
	const char *field = (const char *)record + 4;
	const char *end = (const char *)record + RECORD_BYTES;
	bool have_pair = false;

	if (get_unaligned_le32(record) != crc32(0, record + 4, RECORD_BYTES - 4))
		return false;

	while (field < end && *field) {
		const char *stop = memchr(field, 0, end - field);
		const char *sep, *value;

		if (!stop)
			return false;
		sep = memchr(field, '=', stop - field);
		if (!sep || sep == field)
			return false;
		value = sep + 1;
		if (!strncmp(field, "serialnumber=", 13)) {
			size_t length = stop - value;
			size_t i;

			if (next.serial[0] || !length || length >= sizeof(next.serial))
				return false;
			for (i = 0; i < length; i++)
				if (value[i] < '!' || value[i] > '~')
					return false;
			memcpy(next.serial, value, length);
		} else if (!strncmp(field, "vendor-mac=", 11)) {
			if (have_pair || !read_pair(value, next.mac))
				return false;
			have_pair = true;
		}
		field = stop + 1;
	}
	if (field == end || !next.serial[0] || !have_pair)
		return false;
	identity = next;
	return true;
}

int core62l_read_identity(void)
{
	const int count = RECORD_BYTES / SECTOR_BYTES;
	struct mmc *mmc = find_mmc_device(0);
	struct blk_desc *desc;
	int original, part;
	bool readable = false;
	u8 *buf;

	memset(&identity, 0, sizeof(identity));
	if (!mmc || mmc_init(mmc) || IS_SD(mmc))
		goto read_error;
	desc = mmc_get_blk_desc(mmc);
	if (!desc || !desc->bdev || desc->blksz != SECTOR_BYTES)
		goto read_error;
	buf = malloc_cache_aligned(RECORD_BYTES);
	if (!buf)
		goto read_error;

	original = desc->hwpart;
	for (part = 1; part <= 2; part++) {
		if (blk_select_hwpart(desc->bdev, part) || desc->hwpart != part)
			continue;
		if (blk_dread(desc, 0, count, buf) != count)
			continue;
		readable = true;
		if (decode_record(buf))
			break;
	}
	free(buf);
	if (blk_select_hwpart(desc->bdev, original) || desc->hwpart != original) {
		memset(&identity, 0, sizeof(identity));
		puts("Error: cannot restore the eMMC partition\n");
		return -EIO;
	}
	/* Unprovisioned modules have no usable record. Leave the DT intact. */
	if (readable)
		return 0;

read_error:
	puts("Warning: cannot read eMMC module records\n");
	return 0;
}

/* Re-resolve aliases after edits, which may move nodes within the blob. */
static int port_offset(void *fdt, const char *alias)
{
	int aliases = fdt_path_offset(fdt, "/aliases");
	const char *path;
	int len;

	if (aliases < 0)
		return aliases;
	path = fdt_getprop(fdt, aliases, alias, &len);
	if (!path || len < 3 || path[0] != '/' || memchr(path, 0, len) != path + len - 1)
		return -FDT_ERR_BADPATH;
	return fdt_path_offset(fdt, path);
}

static int update_tree(void *fdt)
{
	const char * const ports[] = { "ethernet0", "ethernet1" };
	int i, node, ret;

	ret = fdt_setprop_string(fdt, 0, "serial-number", identity.serial);
	if (ret)
		return ret;
	for (i = 0; i < 2; i++) {
		node = port_offset(fdt, ports[i]);
		if (node < 0)
			return node;
		if (i && node == port_offset(fdt, ports[0]))
			return -FDT_ERR_BADPATH;
		ret = fdt_setprop(fdt, node, "local-mac-address", identity.mac[i], 6);
		if (ret)
			return ret;
		/* Linux gives mac-address priority over local-mac-address. */
		node = port_offset(fdt, ports[i]);
		if (node < 0)
			return node;
		if (fdt_getprop(fdt, node, "mac-address", NULL)) {
			ret = fdt_setprop(fdt, node, "mac-address", identity.mac[i], 6);
			if (ret)
				return ret;
		}
	}

	return 0;
}

int core62l_fixup_identity(void *fdt)
{
	static const char core_only[] = "inhand,core62l\0ti,am62l3";
	const char *compat;
	void *copy;
	size_t size;
	int len, ret;

	if (!identity.serial[0])
		return 0;
	ret = fdt_check_header(fdt);
	if (ret)
		return ret;

	/* The signed core-only SDFLASH tree deliberately has no Ethernet.
	 * A carrier tree still requires both port aliases.
	 */
	compat = fdt_getprop(fdt, 0, "compatible", &len);
	if (compat && len == (int)sizeof(core_only) &&
	    !memcmp(compat, core_only, sizeof(core_only)))
		return 0;

	/* Commit all three fields together, even on a retry after a failed boot. */
	size = fdt_totalsize(fdt);
	copy = malloc(size);
	if (!copy)
		return -FDT_ERR_NOSPACE;
	memcpy(copy, fdt, size);
	ret = update_tree(copy);
	if (!ret)
		memcpy(fdt, copy, size);
	free(copy);
	return ret;
}
