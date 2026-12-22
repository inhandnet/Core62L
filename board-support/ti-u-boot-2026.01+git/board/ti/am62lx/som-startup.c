// SPDX-License-Identifier: GPL-2.0+
/*
 * Core62L EVM verified boot, redundant bootctl and slot selection.
 * Copyright (C) 2026 Beijing InHand Networks Technology Co., Ltd.
 */
#include <bootm.h>
#include <dm.h>
#include <env.h>
#include <env_internal.h>
#include <fdt_support.h>
#include <fs.h>
#include <malloc.h>
#include <memalign.h>
#include <mmc.h>
#include <part.h>
#include <spl.h>
#include <asm/global_data.h>
#include <asm/unaligned.h>
#include <hexdump.h>
#include <linux/delay.h>
#include <linux/err.h>
#include <linux/sizes.h>
#include <u-boot/crc.h>
#include <u-boot/sha512.h>
#include <configs/som-layout.h>
#include "som-startup.h"

DECLARE_GLOBAL_DATA_PTR;

#define FLASHER_FILE		"flasher.itb"
#define BOOT_TRIES		3
#define BLOCKS_PER_MIB		(SZ_1M / 512)

_Static_assert(CONFIG_ENV_SIZE == SZ_8K &&
	       CONFIG_ENV_OFFSET == SOM_BOOTCTL_OFFSET &&
	       CONFIG_ENV_OFFSET_REDUND == SOM_BOOTCTL_OFFSET_REDUND &&
	       SOM_BOOTCTL_OFFSET >= 34 * 512 &&
	       SOM_BOOTCTL_OFFSET_REDUND >= SOM_BOOTCTL_OFFSET + SZ_8K &&
	       SOM_DEVCRED_OFFSET >= SOM_BOOTCTL_OFFSET_REDUND + SZ_8K &&
	       SOM_DEVCRED_OFFSET + 2 * SOM_DEVCRED_SIZE <= SZ_1M,
	       "raw areas in som-layout.h do not match the env configuration");

static const struct {
	const char *name;
	u32 start_mib;
	u32 size_mib;
	const char *type;
} layout[] = {
#define PART(name, start, size, type) { #name, start, size, type },
	SOM_PARTITIONS(PART)
#undef PART
};

/* Overrides the ROM medium only while trying SD rescue. */
static int boot_mmcdev = -1;
/* GPT change made on the boot medium, reported as som.gpt= for audit */
static const char *gpt_action;

/* ---- Medium and bootctl ------------------------------------------------ */

static struct mmc *open_mmc(int dev)
{
	struct mmc *mmc = find_mmc_device(dev);

	if (!mmc || mmc_init(mmc) ||
	    blk_select_hwpart_devnum(UCLASS_MMC, dev, 0))
		return NULL;
	if (mmc_get_blk_desc(mmc)->blksz != 512)
		return NULL;
	return mmc;
}

/*
 * Env driver override (weak default in drivers/mmc/mmc.c returns 0): while
 * trying SD rescue the env lives on the SD card, not on the eMMC.
 */
int mmc_get_env_dev(void)
{
	return boot_mmcdev < 0 ? bsp_boot_device() : boot_mmcdev;
}

/* Weak in env/mmc.c (no header): the env driver's own copy offsets. */
int mmc_get_env_addr(struct mmc *mmc, int copy, u32 *env_addr);

/*
 * Check both redundant copies before env_load(), so that a missing bootctl
 * is reported once and accurately instead of the generic env messages
 * ("using default environment" is not what startup does).
 */
static int check_bootctl_copies(struct mmc *mmc)
{
	ALLOC_CACHE_ALIGN_BUFFER(env_t, copy, 1);
	struct blk_desc *desc = mmc_get_blk_desc(mmc);
	lbaint_t blocks = DIV_ROUND_UP(CONFIG_ENV_SIZE, desc->blksz);
	bool valid[2];
	u32 offset;
	int i;

	for (i = 0; i < ARRAY_SIZE(valid); i++) {
		if (mmc_get_env_addr(mmc, i, &offset) ||
		    blk_dread(desc, offset / desc->blksz, blocks, copy) != blocks)
			return -EIO;
		valid[i] = crc32(0, copy->data, ENV_SIZE) == copy->crc;
	}
	if (!valid[0] && !valid[1])
		return -ENOMSG;
	if (!valid[0] || !valid[1])
		printf("startup: mmc%d bootctl copy %d invalid; using copy %d\n",
		       boot_mmcdev, valid[0] ? 2 : 1, valid[0] ? 1 : 2);
	return 0;
}

static int decimal_value(const char *s, u32 max, u32 *value)
{
	u32 n = 0;

	if (!s || !*s)
		return -EINVAL;
	for (; *s; s++) {
		if (*s < '0' || *s > '9' || n > max / 10 ||
		    (n == max / 10 && *s - '0' > max % 10))
			return -EINVAL;
		n = n * 10 + *s - '0';
	}
	*value = n;
	return 0;
}

/*
 * Per-slot boot state. A confirmed slot (bootable and successful) boots without
 * any bootctl write; only a trial slot (bootable, not yet successful) counts.
 */
struct slot_state {
	bool bootable;
	bool successful;
	u32 tries;
};

static struct {
	int active;			/* 0 = A, 1 = B */
	struct slot_state slot[2];
} bootctl;

static int slot_value(int slot, const char *field, u32 max, u32 *value)
{
	char name[24];

	snprintf(name, sizeof(name), "BOOT_%c_%s", 'A' + slot, field);
	return decimal_value(env_get(name), max, value);
}

/* -EIO read error, -ENOMSG no valid copy, -EINVAL invalid values. */
static int load_bootctl(struct mmc *mmc)
{
	const char *active;
	u32 bootable, successful, tries;
	int i, ret;

	ret = check_bootctl_copies(mmc);
	if (ret)
		return ret;
	/*
	 * The driver selects the valid redundant copy. Should it still fail, it
	 * restores RAM defaults, which carry no slot state, so the checks below
	 * reject them; the caller then boots read-only.
	 */
	ret = env_load();
	if (ret)
		return ret;
	{
		u32 request;

		if (decimal_value(env_get("EFUSE_REQ"), 2, &request))
			return -EINVAL;
	}
	active = env_get("BOOT_ACTIVE");
	if (!active || (strcmp(active, "A") && strcmp(active, "B")))
		return -EINVAL;
	bootctl.active = *active - 'A';
	for (i = 0; i < ARRAY_SIZE(bootctl.slot); i++) {
		if (slot_value(i, "BOOTABLE", 1, &bootable) ||
		    slot_value(i, "SUCCESSFUL", 1, &successful) ||
		    slot_value(i, "TRIES", BOOT_TRIES, &tries))
			return -EINVAL;
		bootctl.slot[i].bootable = bootable;
		bootctl.slot[i].successful = successful;
		bootctl.slot[i].tries = tries;
	}
	return 0;
}

/* One env_save() per state change: the redundant copy keeps it atomic. */
static int save_bootctl(void)
{
	static const char * const fields[] = { "BOOTABLE", "SUCCESSFUL", "TRIES" };
	char name[24], active[2] = { 'A' + bootctl.active, '\0' };
	int i, f, ret;

	ret = env_set("BOOT_ACTIVE", active);
	for (i = 0; !ret && i < ARRAY_SIZE(bootctl.slot); i++) {
		const struct slot_state *s = &bootctl.slot[i];
		const u32 values[] = { s->bootable, s->successful, s->tries };

		for (f = 0; !ret && f < ARRAY_SIZE(fields); f++) {
			snprintf(name, sizeof(name), "BOOT_%c_%s", 'A' + i, fields[f]);
			ret = env_set_ulong(name, values[f]);
		}
	}
	return ret ? ret : env_save();
}

/* ---- GPT: inspect each copy, then apply the documented five cases ------ */

static int read_gpt(struct blk_desc *desc, lbaint_t lba,
		    gpt_header *head, gpt_entry **entries)
{
	u32 count;
	u32 crc, header_size;
	u64 start;
	int ret;

	*entries = NULL;
	if (blk_dread(desc, lba, 1, head) != 1)
		return -EIO;
	if (le64_to_cpu(head->signature) != GPT_HEADER_SIGNATURE_UBOOT)
		return 0;
	/* Bound all sizes before passing untrusted disk metadata to GPT APIs. */
	header_size = le32_to_cpu(head->header_size);
	if (header_size < sizeof(*head) || header_size > desc->blksz)
		return 0;
	crc = le32_to_cpu(head->header_crc32);
	head->header_crc32 = 0;
	ret = crc32(0, (u8 *)head, header_size) == crc;
	head->header_crc32 = cpu_to_le32(crc);
	if (!ret)
		return 0;
	count = le32_to_cpu(head->num_partition_entries);
	start = le64_to_cpu(head->partition_entry_lba);
	if (!count || count > GPT_ENTRY_NUMBERS ||
	    le32_to_cpu(head->sizeof_partition_entry) != sizeof(gpt_entry) ||
	    start >= desc->lba ||
	    DIV_ROUND_UP(count * sizeof(gpt_entry), desc->blksz) > desc->lba - start)
		return -EINVAL;
	ret = is_gpt_valid(desc, lba, head, entries);
	if (ret != 1)
		*entries = NULL; /* The GPT API frees invalid entries itself. */
	return ret == 1;
}

static bool entry_named(const gpt_entry *entry, const char *name)
{
	int i;

	for (i = 0; i < PARTNAME_SZ; i++) {
		if (le16_to_cpu(entry->partition_name[i]) != (u8)name[i])
			return false;
		if (!name[i])
			return true;
	}
	return false;
}

static bool entry_typed(const gpt_entry *entry, const char *type)
{
	efi_guid_t guid;

	return !uuid_str_to_bin(type, guid.b, UUID_STR_FORMAT_GUID) &&
	       !memcmp(&entry->partition_type_guid, &guid, sizeof(guid));
}

static bool gpt_matches(struct blk_desc *desc, const gpt_header *head,
			const gpt_entry *entries, bool loader_only)
{
	static const efi_guid_t unused;
	int i, wanted = loader_only ? 1 : ARRAY_SIZE(layout);
	u32 count = le32_to_cpu(head->num_partition_entries);

	efi_guid_t product;

	if (uuid_str_to_bin(SOM_DISK_GUID, product.b, UUID_STR_FORMAT_GUID) ||
	    memcmp(&head->disk_guid, &product, sizeof(product)))
		return false;
	if (count < wanted)
		return false;
	if (!loader_only && (le64_to_cpu(head->first_usable_lba) != 34 ||
			     le64_to_cpu(head->last_usable_lba) != desc->lba - 34 ||
			     le64_to_cpu(head->alternate_lba) !=
			     (le64_to_cpu(head->my_lba) == 1 ? desc->lba - 1 : 1)))
		return false;
	for (i = 0; i < count; i++) {
		u64 start, end;

		if (i >= wanted) {
			if (memcmp(&entries[i].partition_type_guid, &unused, sizeof(unused)))
				return false;
			continue;
		}
		start = (u64)layout[i].start_mib * BLOCKS_PER_MIB;
		end = layout[i].size_mib ?
			start + (u64)layout[i].size_mib * BLOCKS_PER_MIB - 1 : desc->lba - 34;
		if (!entry_named(&entries[i], layout[i].name) ||
		    le64_to_cpu(entries[i].starting_lba) != start ||
		    le64_to_cpu(entries[i].ending_lba) != end ||
		    !entry_typed(&entries[i], layout[i].type))
			return false;
	}
	return le64_to_cpu(entries[0].attributes.raw) & BIT(2);
}

static int create_gpt(struct mmc *mmc)
{
	struct blk_desc *desc = mmc_get_blk_desc(mmc);
	struct disk_partition parts[ARRAY_SIZE(layout)] = {};
	int i;

	if (desc->lba <= (u64)layout[ARRAY_SIZE(layout) - 1].start_mib *
			BLOCKS_PER_MIB + 34)
		return -ENOSPC;
	for (i = 0; i < ARRAY_SIZE(layout); i++) {
		strlcpy((char *)parts[i].name, layout[i].name, sizeof(parts[i].name));
		parts[i].start = (u64)layout[i].start_mib * BLOCKS_PER_MIB;
		parts[i].size = (u64)layout[i].size_mib * BLOCKS_PER_MIB;
		parts[i].blksz = 512;
		parts[i].bootable = i ? 0 : PART_BOOTABLE;
		disk_partition_set_type_guid(&parts[i], layout[i].type);
		snprintf(parts[i].uuid, sizeof(parts[i].uuid),
			 SOM_PARTITION_UUID_PREFIX "-%012x", i + 1);
	}
	printf("startup: creating complete GPT on mmc%d\n", boot_mmcdev);
	return gpt_restore(desc, SOM_DISK_GUID, parts, ARRAY_SIZE(parts));
}

static int prepare_gpt(struct mmc *mmc, bool rescue)
{
	ALLOC_CACHE_ALIGN_BUFFER_PAD(gpt_header, primary, 1, 512);
	ALLOC_CACHE_ALIGN_BUFFER_PAD(gpt_header, backup, 1, 512);
	struct blk_desc *desc = mmc_get_blk_desc(mmc);
	gpt_entry *a = NULL, *b = NULL;
	int va, vb, ret = -EINVAL;

	gpt_action = NULL;
	va = read_gpt(desc, 1, primary, &a);
	if (va < 0)
		goto out;
	/* A fresh image must be expanded before attempting backup repair. */
	if (va && gpt_matches(desc, primary, a, true)) {
		if (rescue || boot_mmcdev || IS_SD(mmc))
			goto out;
		ret = create_gpt(mmc);
		if (!ret)
			gpt_action = "created";
		goto out;
	}
	vb = read_gpt(desc, desc->lba - 1, backup, &b);
	if (vb < 0)
		goto out;
	/* Never overwrite an unrecognized disk layout. */
	if ((!va && !vb) ||
	    (va && !gpt_matches(desc, primary, a, false)) ||
	    (vb && !gpt_matches(desc, backup, b, false)) ||
	    (va && vb && (memcmp(&primary->disk_guid, &backup->disk_guid,
				  sizeof(primary->disk_guid)) ||
			 le32_to_cpu(primary->partition_entry_array_crc32) !=
			 le32_to_cpu(backup->partition_entry_array_crc32)))) {
		ret = -EINVAL;
		goto out;
	}
	if ((!va || !vb) && !rescue) {
		printf("startup: repairing GPT on mmc%d\n", boot_mmcdev);
		ret = gpt_repair_headers(desc);
		if (!ret)
			gpt_action = "repaired";
	} else {
		ret = 0;
	}
 out:
	free(a);
	free(b);
	if (!ret)
		part_init(desc);
	return ret;
}

#ifdef CONFIG_CORE62L_PROVISION
#define EFUSE_FILE "EFUSE.BIN"
static int read_efuse_blob(struct blk_desc *desc, u8 **blob, size_t *length)
{
	struct disk_partition part;
	loff_t size, actual;
	int number, ret;

	number = part_get_info_by_name(desc, "loader", &part);
	if (number < 0)
		return number;
	/* Each fs_* call closes the filesystem; select the partition again. */
	ret = fs_set_blk_dev_with_part(desc, number);
	if (!ret)
		ret = fs_size(EFUSE_FILE, &size);
	if (ret)
		return -ENOENT;
	if (size < 8 + 20 + 64 || size > SZ_4K * 3)
		return -EINVAL;
	*blob = malloc_cache_aligned(size);
	if (!*blob)
		return -ENOMEM;
	ret = fs_set_blk_dev_with_part(desc, number);
	if (!ret)
		ret = fs_read(EFUSE_FILE, (ulong)*blob, 0, size, &actual);
	if (ret || actual != size) {
		free(*blob);
		*blob = NULL;
		return -EIO;
	}
	*length = size;
	return 0;
}

static int save_efuse_result(const char *result)
{
	int ret = env_set("EFUSE_REQ", "0");

	if (!ret)
		ret = env_set("EFUSE_RESULT", result);
	return ret ? ret : env_save();
}

static int process_efuse_request(struct blk_desc *desc)
{
	const char *result = "err:bad-data";
	u8 *blob = NULL;
	size_t length = 0;
	bool burned = false;
	int ret;

	if (strcmp(env_get("EFUSE_REQ"), "1"))
		return 0;
	if (bsp_device_type() == SOM_DEV_HS_SE)
		return save_efuse_result("err:already-fused");
	if (bsp_device_type() != SOM_DEV_HS_FS)
		return save_efuse_result("err:device-type");
	/* Burn only under a confirmed system; a trial slot keeps the request. */
	if (!bootctl.slot[bootctl.active].bootable ||
	    !bootctl.slot[bootctl.active].successful) {
		puts("startup: eFuse request waits for a confirmed slot\n");
		return 0;
	}
	if (read_efuse_blob(desc, &blob, &length))
		goto finish;
	switch (bsp_efuse_check(desc, blob, length, (u8[SHA512_SUM_LEN]){ 0 })) {
	case SOM_EFUSE_OK:
		break;
	case SOM_EFUSE_BAD_DATA:
		result = "err:bad-data";
		goto finish;
	case SOM_EFUSE_KEY_MISMATCH:
		result = "err:key-mismatch";
		goto finish;
	case SOM_EFUSE_DEFAULT_KEY:
		result = "err:default-key";
		goto finish;
	}
	result = "err:hardware";
	if (bsp_efuse_hw_ready())
		goto finish;
	/* Clear the request before irreversible work: a reset must not replay it. */
	ret = save_efuse_result("err:interrupted");
	if (ret)
		goto release;
	burned = !bsp_efuse_burn(blob, length);
	result = burned ? "ok" : "err:burn-failed";
 finish:
	printf("startup: eFuse result %s\n", result);
	ret = save_efuse_result(result);
 release:
	bsp_efuse_hw_release();
	free(blob);
	if (burned) {
		/* Reset even when writing the final result failed; request is cleared. */
		bsp_pmic_cold_reset();
		puts("startup: PMIC cold reset did not complete; waiting for watchdog\n");
		for (;;)
			udelay(1000);
	}
	return ret;
}

#endif

/* ---- Signed raw FIT and A/B boot --------------------------------------- */

static bool has_required_fit_key(void)
{
	const void *blob = gd->fdt_blob;
	int signature = fdt_path_offset(blob, "/signature"), node;

	if (signature < 0)
		return false;
	fdt_for_each_subnode(node, blob, signature) {
		int len;
		const char *required = fdt_getprop(blob, node, "required", &len);

		if (required && len == 5 && !memcmp(required, "conf", 5))
			return true;
	}
	return false;
}

static int read_slot_fit(struct blk_desc *desc, char slot)
{
	const ulong fit_addr = bsp_fit_load_addr();
	const ulong fit_max = bsp_fit_max_size();
	ALLOC_CACHE_ALIGN_BUFFER(u8, header, 512);
	struct disk_partition part;
	char name[] = "boot_a";
	u32 size;
	lbaint_t blocks;

	name[5] = slot - 'A' + 'a';
	if (part_get_info_by_name(desc, name, &part) < 0 ||
	    blk_dread(desc, part.start, 1, header) != 1)
		return -EIO;
	if (fdt_check_header(header))
		return -EBADMSG;
	size = fdt_totalsize(header);
	blocks = DIV_ROUND_UP(size, 512);
	if (size < sizeof(struct fdt_header) || size > fit_max ||
	    blocks > part.size || fit_addr < gd->ram_base ||
	    fit_addr + blocks * 512 > gd->ram_base + gd->ram_size)
		return -E2BIG;
	if (blk_dread(desc, part.start, blocks, (void *)fit_addr) != blocks)
		return -EIO;
	/* Embedded data only: totalsize must cover every component we boot. */
	return fdt_check_full((void *)fit_addr, size);
}

static int check_slot_fit(const char *config)
{
	void *fit = (void *)bsp_fit_load_addr();
	static const char * const components[] = { "kernel", "fdt", "ramdisk" };
	int node, i;

	if (!has_required_fit_key())
		return -ENOKEY;
	node = fit_conf_get_node(fit, config);
	if (node < 0)
		return node;
	/* bootm_run() performs signature/hash verification once, before loading
	 * or modifying the components. Here we only enforce our image format.
	 */
	for (i = 0; i < ARRAY_SIZE(components); i++) {
		int image = fit_conf_get_prop_node(fit, node, components[i], IH_PHASE_NONE);
		int len;

		if (image < 0 || !fdt_getprop(fit, image, "data", &len) || len <= 0 ||
		    fdt_getprop(fit, image, "data-position", NULL) ||
		    fdt_getprop(fit, image, "data-offset", NULL))
			return -EBADMSG;
	}
	return 0;
}

static int set_bootargs(char slot, bool fallback)
{
	const char *type, *console = bsp_console_args();
	char args[384];

	switch (bsp_device_type()) {
	case SOM_DEV_HS_FS:
		type = "HS-FS";
		break;
	case SOM_DEV_HS_SE:
		type = "HS-SE";
		break;
	default:
		return -ENODEV;
	}
	/* A read-only fallback boot never forwards requests; Linux rebuilds bootctl. */
	snprintf(args, sizeof(args),
		 "%s rauc.slot=%c som.bootdev=mmc%d som.device_type=%s gpt%s%s%s",
		 console, slot, boot_mmcdev, type,
		 gpt_action ? " som.gpt=" : "", gpt_action ? gpt_action : "",
		 fallback ? " som.bootctl=fallback" : "");
	if (env_set("verify", "yes"))
		return -EINVAL;
	return env_set("bootargs", args);
}

static int try_slot(struct blk_desc *desc, char slot, bool fallback)
{
	struct bootm_info bmi;
	static const char config[] = "conf-evm";
	char address[64];
	int ret;

	ret = read_slot_fit(desc, slot);
	if (!ret)
		ret = check_slot_fit(config);
	if (!ret)
		ret = set_bootargs(slot, fallback);
	if (ret)
		return ret;
	snprintf(address, sizeof(address), "%lx#%s", bsp_fit_load_addr(), config);
	bootm_init(&bmi);
	bmi.addr_img = address;
	/*
	 * Recoverable errors return for slot fallback. BOOTM_ERR_RESET instead
	 * resets inside bootm: a trial slot is bounded by its saved count; a
	 * confirmed slot passed signature checks and once booted, so a
	 * deterministic failure there cannot occur.
	 */
	return bootm_run(&bmi);
}

enum slot_action { SLOT_SKIP, SLOT_BOOT, SLOT_COUNT, SLOT_DISABLE };

static enum slot_action slot_action(int i)
{
	const struct slot_state *s = &bootctl.slot[i], *o = &bootctl.slot[!i];

	if (!s->bootable)
		return SLOT_SKIP;
	if (s->successful)
		return SLOT_BOOT;		/* confirmed: no count, no write */
	if (s->tries < BOOT_TRIES)
		return SLOT_COUNT;		/* trial */
	/* Trial exhausted; the last bootable slot is never disabled. */
	return o->bootable ? SLOT_DISABLE : SLOT_BOOT;
}

/* Active slot first, then the other one. Writes only for trial slots. */
static void boot_slots(struct blk_desc *desc)
{
	const int first = bootctl.active; /* fixed order: a revert changes active */
	int n, ret;

	for (n = 0; n < ARRAY_SIZE(bootctl.slot); n++) {
		int i = first ^ n;
		struct slot_state *s = &bootctl.slot[i];

		switch (slot_action(i)) {
		case SLOT_SKIP:
			continue;
		case SLOT_DISABLE:
			printf("startup: mmc%d slot %c failed %u trial boots; reverting to slot %c\n",
			       boot_mmcdev, 'A' + i, s->tries, 'A' + !i);
			s->bootable = false;
			s->tries = 0;
			bootctl.active = !i;
			save_bootctl(); /* if lost, the next boot repeats this */
			continue;
		case SLOT_COUNT:
			s->tries++;
			if (save_bootctl() && bootctl.slot[!i].bootable) {
				/* Never try an uncounted trial while another slot can boot. */
				s->tries--;
				continue;
			}
			printf("startup: mmc%d slot %c trial %u/%u\n",
			       boot_mmcdev, 'A' + i, s->tries, BOOT_TRIES);
			break;
		case SLOT_BOOT:
			printf("startup: mmc%d slot %c\n", boot_mmcdev, 'A' + i);
			break;
		}
		ret = try_slot(desc, 'A' + i, false);
		printf("startup: mmc%d slot %c did not boot (%d)\n", boot_mmcdev, 'A' + i, ret);
	}
}

/* bootctl unreadable: try both slots in fixed order; write nothing. */
static void boot_fallback(struct blk_desc *desc)
{
	int i, ret;

	for (i = 0; i < ARRAY_SIZE(bootctl.slot); i++) {
		printf("startup: mmc%d slot %c (read-only fallback)\n", boot_mmcdev, 'A' + i);
		ret = try_slot(desc, 'A' + i, true);
		printf("startup: mmc%d slot %c did not boot (%d)\n", boot_mmcdev, 'A' + i, ret);
	}
}

/*
 * SDFLASH card (MBR, one FAT partition): loader plus flasher.itb, a FIT signed
 * with the kernel key whose conf-core boots the core-only DTB and the flasher
 * initramfs that writes the release image to the eMMC. Returns 0 if the SD
 * card is not an SDFLASH card; otherwise it only returns on failure: booted
 * from that card the caller must stop (the card has no GPT and must never be
 * repartitioned), booted from the eMMC it boots the eMMC instead.
 */
static int boot_flasher(void)
{
	static const char config[] = "conf-core";
	const ulong fit_addr = bsp_fit_load_addr();
	const ulong fit_max = bsp_fit_max_size();
	struct mmc *mmc = open_mmc(1);
	struct bootm_info bmi;
	struct blk_desc *desc;
	char address[64], args[96];
	loff_t size, actual;
	int ret;

	if (!mmc || !IS_SD(mmc))
		return 0;
	desc = mmc_get_blk_desc(mmc);
	/* Each fs_* call closes the filesystem; select the partition again. */
	if (fs_set_blk_dev_with_part(desc, 1) || fs_size(FLASHER_FILE, &size))
		return 0;
	puts("startup: SDFLASH card; starting the flasher\n");
	if (size < sizeof(struct fdt_header) || size > fit_max)
		return -E2BIG;
	ret = fs_set_blk_dev_with_part(desc, 1);
	if (!ret)
		ret = fs_read(FLASHER_FILE, fit_addr, 0, size, &actual);
	if (ret || actual != size)
		return -EIO;
	if (fdt_check_full((void *)fit_addr, size))
		return -EBADMSG;
	ret = check_slot_fit(config);
	if (ret)
		return ret;
	/* Same console as the system boot: it is the BSP's, not the SoC family's. */
	snprintf(args, sizeof(args), "%s som.flasher=1", bsp_console_args());
	if (env_set("bootargs", args) || env_set("verify", "yes"))
		return -EINVAL;
	snprintf(address, sizeof(address), "%lx#%s", fit_addr, config);
	bootm_init(&bmi);
	bmi.addr_img = address;
	ret = bootm_run(&bmi);
	return ret ? ret : -EFAULT;
}

static int boot_medium(int dev, bool rescue)
{
	struct blk_desc *desc;
	struct mmc *mmc;
	int ret;

	boot_mmcdev = dev;
	mmc = open_mmc(dev);
	if (!mmc || !!IS_SD(mmc) != !!dev)
		return -ENODEV;
	ret = prepare_gpt(mmc, rescue);
	if (ret) {
		printf("startup: mmc%d GPT unavailable or layout differs (%d)\n", dev, ret);
		return ret;
	}
	desc = mmc_get_blk_desc(mmc);
	ret = load_bootctl(mmc);
	if (ret) {
		if (ret == -ENOMSG || ret == -EINVAL)
			printf("startup: mmc%d bootctl %s; booting read-only\n", dev,
			       ret == -ENOMSG ? "has no valid copy" : "values invalid");
		else
			printf("startup: mmc%d bootctl read error (%d); booting read-only\n",
			       dev, ret);
		boot_fallback(desc);
		return ret;
	}
#ifdef CONFIG_CORE62L_PROVISION
	if (!rescue && !dev && !IS_SD(mmc))
		process_efuse_request(desc);
#endif
	boot_slots(desc);
	return -ENOENT;
}

/* Board identity is read once in board_late_init(). */
int startup_boot(void)
{
	int dev = bsp_boot_device();
	int ret;

	if (dev < 0)
		goto stop;
	printf("startup: boot medium %s (mmc%d)\n", dev ? "SD card" : "eMMC", dev);
	/*
	 * A signed installer takes priority over the system on either medium.
	 * Check card detect first to keep an empty slot off the eMMC boot path.
	 * Never pass a rejected installer to GPT handling on the same card.
	 */
	ret = 0;
	if (dev || bsp_sd_card_inserted()) {
		puts("startup: checking SD for " FLASHER_FILE "\n");
		ret = boot_flasher();
	}
	if (ret && dev)
		goto flasher_failed;
	if (ret)
		printf("startup: SDFLASH card not used (%d); booting the eMMC\n", ret);
	boot_medium(dev, false);
	if (!dev) {
		/* Card detect may have settled or a rescue card may now be present. */
		puts("startup: trying signed SD rescue\n");
		ret = boot_flasher();
		if (ret)
			goto flasher_failed;
		boot_medium(1, true);
	}
	goto stop;
 flasher_failed:
	printf("startup: flasher did not boot (%d)\n", ret);
 stop:
	puts("startup: no bootable system; waiting for watchdog reset\n");
	for (;;)
		udelay(1000);
	return 0;
}
