/* SPDX-License-Identifier: BSD-3-Clause */
/*
 * Core62L DDR4 register initialisation values (TF-A BL1)
 *
 * QCHP QN4A512M16S-32BI: DDR4 x16, 8Gb B-die (1GB), 1 rank
 * 800MHz (1600MT/s), CL14 (Read DBI) / CWL9, tRCD/tRP 13.75ns, tRFC1 350ns,
 * Operating temperature range -40C to 95C (tREFI 3.9us)
 *
 * Generated with the SysConfig DDR Configuration Tool (Processor_DDR_Config
 * v0.10.40, SysConfig 1.28.1) for the Core62L 1 GiB board. Register values are
 * copied verbatim from k3-am62Lx-ddr-config.dtsi.
 */

#ifndef CORE62L_DDR4_1GB_800_H
#define CORE62L_DDR4_1GB_800_H

/*
 * Not emitted by the tool for DDR4. TF-A only uses ddr_freq0 for LPDDR4
 * (am62l-ddrss.c: DDR4 programs the PLL with ddr_freq1 and never runs the
 * FSP clock-change loop), but am62lx_ddr_config.c references the macro.
 */
#define DDRSS_PLL_FREQUENCY_0 25000000

#include "core62l_ddr4_1gb_800.dtsi"

#endif /* CORE62L_DDR4_1GB_800_H */
