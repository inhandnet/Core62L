#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail
cd "$(dirname "$0")/.."
root="$PWD"
out=$(realpath -e "${1:?supply the BSP build directory}")
dtb=linux/arch/arm64/boot/dts/ti/k3-am62l3-evm.dtb
image=linux/arch/arm64/boot/Image
python3 -I scripts/check-linux.py "$out/$dtb" AM62L31
python3 -I scripts/check-linux.py "$out/linux/arch/arm64/boot/dts/ti/k3-am62l3-core62l.dtb" AM62L31 --installer
python3 -I scripts/check-uboot.py "$out/uboot" AM62L31
python3 -I - "$out" "$image" <<'PY'
from pathlib import Path
import re, sys
base = Path(sys.argv[1])
linux = base / 'linux'
config = set((linux / '.config').read_text().splitlines())
required = {'CONFIG_PREEMPT_RT=y'}
for name in ('hardware', 'runtime'):
    required.update(x for x in Path(f'configs/{name}.config').read_text().splitlines()
                    if x.startswith(('CONFIG_', '# CONFIG_')))
missing = required - config
if missing:
    sys.exit('Missing settings: ' + ', '.join(sorted(missing)))
rows = (linux / 'modules.order').read_text().splitlines()
expected = {Path(row).with_suffix('.ko') for row in rows}
actual = {p.relative_to(linux) for p in linux.rglob('*.ko') if p.stat().st_size}
if not rows or len(rows) != len(expected) or expected != actual:
    sys.exit('Modules do not match modules.order')
data = (base / sys.argv[2]).read_bytes()
if not re.search(rb'Linux version \S+ \(builder@local\)', data):
    sys.exit('Unexpected build identity')
for path in [None, *expected]:
    blob = data if path is None else (linux / path).read_bytes()
    if str(Path.home()).encode() + b'/' in blob:
        sys.exit('Local home directory in build output')
print(f'PASS: {len(required)} kernel settings, {len(rows)} modules and build identity')
PY
cd "$out"
files=(boot/bl1.bin boot/bl31.bin boot/bl32.bin boot/tiboot3.bin boot/tispl.bin boot/u-boot.img uboot/u-boot.bin uboot/spl/u-boot-spl.bin "$image" "$dtb" linux/modules.order)
for file in "${files[@]}"; do test -s "$file"; done
sha256sum "${files[@]}" | tee components.sha256
extra=(linux/.config linux/include/config/kernel.release linux/modules.builtin linux/modules.builtin.modinfo)
while IFS= read -r obj; do
    [[ "$obj" =~ ^[a-zA-Z0-9_./+-]+\.o$ && "$obj" != /* && "$obj" != *..* ]]
    extra+=("linux/${obj%.o}.ko")
done < linux/modules.order
sha256sum "${extra[@]}" >> components.sha256
echo "Additional kernel inputs and modules: ${#extra[@]}"
/usr/bin/python3 -IB "$root/scripts/check_memory.py" "$out"
