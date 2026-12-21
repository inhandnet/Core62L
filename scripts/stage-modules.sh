#!/bin/bash
# SPDX-License-Identifier: Apache-2.0
# Stage the verified kernel modules without installing onto the build host.
set -eu
tree=$1
out=$2
version=$(cat "$tree/include/config/kernel.release")
[[ $version =~ ^[0-9]+[.][0-9]+[.][0-9]+-core62l$ ]]
mkdir "$out"
base="$out/usr/lib/modules/$version"
mkdir -p "$base"
while IFS= read -r obj; do
 module=${obj%.o}.ko
 [[ $module != /* && "$module" != *..* && -s "$tree/$module" ]]
 install -D -m 0644 "$tree/$module" "$base/kernel/$module"
done < "$tree/modules.order"
for name in modules.builtin modules.builtin.modinfo; do install -m 0644 "$tree/$name" "$base/";done
sed 's@^@kernel/@;s/\.o$/.ko/' "$tree/modules.order" >"$base/modules.order"
ln -s usr/lib "$out/lib"
depmod -b "$out" "$version"
total=$(wc -l < "$tree/modules.order")
test "$total" -gt 0
test "$(wc -l < "$base/modules.dep")" = "$total"
echo PASS "$total" modules
