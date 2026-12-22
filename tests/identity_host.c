// SPDX-License-Identifier: GPL-2.0+
/* In-memory MMC double. No write primitive or access to a block device. */
#include <assert.h>
#include <errno.h>
#include <libfdt.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <zlib.h>

typedef uint8_t u8;
struct mmc { int sd; };
struct blk_desc { int hwpart, blksz; void *bdev; };
static struct mmc card;
static struct blk_desc desc;
static u8 records[2][8192], snapshot[2][8192];
static int missing, fail_init, fail_desc, fail_alloc, fail_select, stale_select;
static int short_read, selections, reads, notices, count;
#define IS_SD(c) ((c)->sd)
static struct mmc *find_mmc_device(int n) { assert(!n); return missing ? NULL : &card; }
static int mmc_init(struct mmc *c) { assert(c == &card); return fail_init; }
static struct blk_desc *mmc_get_blk_desc(struct mmc *c)
{
	assert(c == &card);
	return fail_desc ? NULL : &desc;
}
static void *malloc_cache_aligned(size_t n) { return fail_alloc ? NULL : malloc(n); }
static int blk_select_hwpart(void *dev, int part)
{
	assert(dev == &desc && part >= 0 && part <= 2);
	selections = selections * 10 + part;
	if (part == fail_select)
		return -EIO;
	if (part != stale_select)
		desc.hwpart = part;
	return 0;
}
static int blk_dread(struct blk_desc *dev, int start, int blocks, void *buf)
{
	int p = dev->hwpart;

	assert(dev == &desc && (p == 1 || p == 2) && start == 0 && blocks == 16);
	reads = reads * 10 + p;
	memcpy(buf, records[p - 1], 8192);
	return (short_read == 3 || p == short_read) ? 15 : 16;
}
static uint32_t get_unaligned_le32(const u8 *p)
{
	return p[0] | p[1] << 8 | p[2] << 16 | (uint32_t)p[3] << 24;
}
static int hex2bin(u8 *dst, const char *s, size_t n)
{
	assert(n == 1);
	const char *hex = "0123456789abcdefABCDEF";
	const char *a = strchr(hex, s[0]), *b = strchr(hex, s[1]);
	if (!a || !b)
		return -1;
	*dst = ((a - hex >= 16 ? a - hex - 6 : a - hex) << 4) |
		(b - hex >= 16 ? b - hex - 6 : b - hex);
	return 0;
}
static int is_valid_ethaddr(const u8 *p)
{
	return !(p[0] & 1) && memcmp(p, (u8[6]){}, 6);
}
static int notice(const char *s)
{
	assert(!notices);
	if (!strcmp(s, "Warning: cannot read eMMC module records\n"))
		notices = 1;
	else {
		assert(!strcmp(s, "Error: cannot restore the eMMC partition\n"));
		notices = 2;
	}
	return 0;
}
#define puts notice
#include "identity.c"
#undef puts

static u8 tree[262144], before[sizeof(tree)], reference[sizeof(tree)];
static const char *ports[] = { "ethernet0", "ethernet1" };
static const u8 addresses[][6] = {{2,0,0,0,0,0xaa}, {2,0,0,0,0,0xbb}};
static char pair[36];

static void seal(u8 *r)
{
	uint32_t c = crc32(0, r + 4, 8188);
	for (int i = 0; i < 4; i++)
		r[i] = c >> (i * 8);
}
static void record(int idx, const char *sn, const char *mac, const char *extra)
{
	u8 *r = records[idx];
	char *p = (char *)r + 4;
	memset(r, 0, 8192);
	if (sn)
		p += sprintf(p, "serialnumber=%s", sn) + 1;
	if (mac)
		p += sprintf(p, "vendor-mac=%s", mac) + 1;
	if (extra)
		strcpy(p, extra);
	seal(r);
}
static void reset(void)
{
	desc = (struct blk_desc){0, 512, &desc};
	missing = card.sd = fail_init = fail_desc = fail_alloc = 0;
	notices = reads = selections = short_read = 0;
	stale_select = fail_select = -1;
	record(0, "SampleA", pair, "unrelated=private");
	record(1, "SampleB", pair, NULL);
	assert(!fdt_open_into(reference, tree, sizeof(tree)));
}
static void check(const char *sn, int expected_reads, int expected_switches, int err)
{
	int original = desc.hwpart;
	memcpy(snapshot, records, sizeof(records));
	memcpy(before, tree, sizeof(tree));
	assert(core62l_read_identity() == err);
	assert(!memcmp(snapshot, records, sizeof(records)));
	assert(reads == expected_reads && selections == expected_switches);
	assert(err || desc.hwpart == original);
	/* A readable but unprovisioned module is normal. */
	assert(notices == (err ? 2 : (!expected_reads || short_read == 3)));
	assert(!core62l_fixup_identity(tree));
	if (!sn) {
		assert(!memcmp(before, tree, sizeof(tree)));
	} else {
		int len;
		const char *serial = fdt_getprop(tree, 0, "serial-number", &len);
		assert(serial && (size_t)len == strlen(sn)+1 && !strcmp(serial, sn));
		assert(!fdt_getprop(tree, 0, "unrelated", NULL));
		for (int i = 0; i < 2; i++) {
			int node = fdt_path_offset(tree, ports[i]);
			const u8 *v = fdt_getprop(tree, node, "local-mac-address", &len);
			assert(v && len == 6 && !memcmp(v, addresses[i], 6));
			v = fdt_getprop(tree, node, "mac-address", &len);
			if (fdt_getprop(before, fdt_path_offset(before, ports[i]), "mac-address", NULL))
				assert(v && len == 6 && !memcmp(v, addresses[i], 6));
			else
				assert(!v);
		}
		assert(!fdt_check_full(tree, sizeof(tree)));
	}
	count++;
}
static void reject(void)
{
	memset(records[1], 0, 8192);
	check(NULL, 12, 120, 0);
}
static void reject_tree(void)
{
	memcpy(before, tree, sizeof(tree));
	assert(core62l_fixup_identity(tree) < 0);
	assert(!memcmp(before, tree, sizeof(tree)));
	count++;
}
int main(int argc, char **argv)
{
	assert(argc == 2);
	FILE *f = fopen(argv[1], "rb");
	assert(f && fread(reference,1,sizeof(reference),f)>0 && feof(f));
	fclose(f);
	assert(!fdt_check_full(reference, sizeof(reference)));
	for (int i=0; i<2; i++)
		assert(snprintf(pair + 18*i, 18, "02:00:00:00:00:%02x", addresses[i][5]) == 17);
	pair[17]='-'; pair[15]='A';
	reset(); check("SampleA",1,10,0);
	reset(); records[0][8000]^=1; check("SampleB",12,120,0);
	reset(); record(0, "Partial", NULL, NULL); check("SampleB",12,120,0);
	reset(); short_read=1; check("SampleB",12,120,0);
	reset(); fail_select=1; check("SampleB",2,120,0);
	reset(); stale_select=1; check("SampleB",2,120,0);
	reset(); desc.hwpart=2; check("SampleA",1,12,0);
	reset(); fail_select=0; check(NULL,1,10,-EIO);
	reset(); stale_select=0; check(NULL,1,10,-EIO);
	reset(); missing=1; check(NULL,0,0,0);
	reset(); card.sd=1; check(NULL,0,0,0);
	reset(); fail_init=1; check(NULL,0,0,0);
	reset(); fail_desc=1; check(NULL,0,0,0);
	reset(); fail_alloc=1; check(NULL,0,0,0);
	reset(); desc.blksz=4096; check(NULL,0,0,0);
	reset(); desc.bdev=NULL; check(NULL,0,0,0);
	reset(); memset(records, 0, sizeof(records)); check(NULL,12,120,0);
	reset(); memset(records, 0xff, sizeof(records)); check(NULL,12,120,0);
	reset(); short_read=3; check(NULL,12,120,0);
	reset(); records[0][0]^=1; reject();
	reset(); record(0,NULL,pair,NULL); reject();
	reset(); record(0,"",pair,NULL); reject();
	reset(); record(0,"Bad\nData",pair,NULL); reject();
	reset(); record(0,"X",NULL,NULL); reject();
	reset(); record(0,"X",pair,"serialnumber=Y"); reject();
	char duplicate[64]; sprintf(duplicate,"vendor-mac=%s",pair);
	reset(); record(0,"X",pair,duplicate); reject();
	reset(); record(0,"X",pair,"broken"); reject();
	reset(); record(0,"X",pair,"=data"); reject();
	reset(); memset(records[0]+4,'x',8188); seal(records[0]); reject();
	reset(); memset(records[0]+60,'x',8132); records[0][60]='a'; records[0][61]='=';
	records[0][8191]=0; seal(records[0]); reject();
	char sn[65]; memset(sn,'A',64);sn[64]=0;
	reset(); record(0,sn,pair,NULL); reject();
	sn[63]=0; reset(); record(0,sn,pair,NULL); check(sn,1,10,0);
	const int positions[]={0,1,2,17,19,32,34};
	const char invalid[]={'Z','3','-','/', '1', 'x',0};
	for (size_t i=0;i<sizeof(invalid);i++) {
		char bad[36]; memcpy(bad,pair,sizeof(pair)); bad[positions[i]]=invalid[i];
		reset(); record(0,"X",bad,NULL); reject();
	}
	char bad[36]; memcpy(bad,pair,sizeof(pair)); memcpy(bad+18,pair,17);
	reset(); record(0,"X",bad,NULL); reject();
	bad[1]=bad[15]=bad[16]='0';
	reset(); record(0,"X",bad,NULL); reject();
	reset(); assert(!fdt_delprop(tree,fdt_path_offset(tree,ports[0]),"mac-address"));
	check("SampleA",1,10,0);
	reset(); assert(!fdt_delprop(tree,fdt_path_offset(tree,"/aliases"),ports[1])); reject_tree();
	reset(); char path[256]; assert(!fdt_get_path(tree,fdt_path_offset(tree,ports[0]),path,sizeof(path)));
	assert(!fdt_setprop_string(tree,fdt_path_offset(tree,"/aliases"),ports[1],path)); reject_tree();
	reset(); assert(!fdt_setprop_string(tree,fdt_path_offset(tree,"/aliases"),ports[1],"ethernet1")); reject_tree();
	reset(); assert(!fdt_pack(tree)); reject_tree();
	reset();
	assert(!core62l_read_identity());
	assert(!fdt_del_node(tree, fdt_path_offset(tree, "/aliases")));
	static const char evm[] = "inhand,core62l-evm\0inhand,core62l\0ti,am62l3";
	assert(!fdt_setprop(tree, 0, "compatible", evm, sizeof(evm)));
	reject_tree();
	static const char core_only[] = "inhand,core62l\0ti,am62l3";
	assert(!fdt_setprop(tree, 0, "compatible", core_only, sizeof(core_only)));
	memcpy(before, tree, sizeof(tree));
	assert(!core62l_fixup_identity(tree));
	assert(!memcmp(before, tree, sizeof(tree)));
	count++;
	printf("PASS %d identity cases\n",count);
	return 0;
}
