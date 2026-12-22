#!/usr/bin/env python3
"""Generate U-Boot constants and factory bootctl from the EVM layout."""
from pathlib import Path
import tomllib
def som_layout_text(data):
    parts = data["partitions"]
    guid = data["guid"]
    raw = data["raw"]
    img = data["image"]
    lines = ["/* GENERATED from layout/layout.toml by layout/gen.py; do not edit. */",
             "#ifndef _SOM_LAYOUT_H", "#define _SOM_LAYOUT_H", ""]
    for kind in ("ESP", "LINUX", "BOOT", "ROOTFS"):
        lines.append(f'#define SOM_GUID_{kind}\t"{guid[kind]}"')
    lines += ["",
              f"#define SOM_BOOTCTL_OFFSET\t\t{raw['bootctl_offset']:#x}",
              f"#define SOM_BOOTCTL_OFFSET_REDUND\t{raw['bootctl_offset_redund']:#x}",
              f"#define SOM_DEVCRED_OFFSET\t\t{raw['devcred_offset']:#x}",
              f"#define SOM_DEVCRED_SIZE\t\t{raw['devcred_size']:#x}",
              "#define SOM_PARTITIONS(PART) \\"]
    items = list(parts.items())
    for i, (name, (start, size, kind)) in enumerate(items):
        end = " \\" if i < len(items) - 1 else ""
        lines.append(f"\tPART({name},{' ' * (8 - len(name))}{start:>4}, {' ' * (4 - len(str(size)))}{size:>3}, SOM_GUID_{kind}){end}")
    lines += ["",
              f'#define SOM_DISK_GUID\t\t"{img["disk_guid"]}"',
              f'#define SOM_PARTITION_UUID_PREFIX\t"{img["partition_uuid_prefix"]}"',
              f"#define SOM_ENV_SIZE\t\t{img['env_size']:#x}",
              "", "#endif /* _SOM_LAYOUT_H */"]
    return "\n".join(lines) + "\n"



if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    data = tomllib.loads((root / 'layout/layout.toml').read_text())
    h = root / 'board-support/ti-u-boot-2026.01+git/include/configs/som-layout.h'
    flags = '#define CORE62L_BOOTCTL_FLAGS "' + data['image']['bootctl_writable'] + '"'
    h.write_text(som_layout_text(data).replace('#endif /* _SOM_LAYOUT_H */', flags + '\n#endif /* _SOM_LAYOUT_H */'))
    (root/'layout/bootctl-default.env').write_text(''.join(f"{k}={v}\n" for k,v in data['factory'].items()))
