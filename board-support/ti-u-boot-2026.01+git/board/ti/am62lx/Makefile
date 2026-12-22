#
# Copyright (C) 2025 Texas Instruments Incorporated - https://www.ti.com/
#
# SPDX-License-Identifier:     GPL-2.0+
#

obj-y	+= evm.o
ifndef CONFIG_XPL_BUILD
obj-$(CONFIG_OF_BOARD_SETUP) += identity.o
obj-$(CONFIG_CORE62L_AB) += startup.o som-startup.o
endif
