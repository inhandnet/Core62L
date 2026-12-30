#!/bin/bash
# 在已有基础包上增量安装几个 deb，其余文件不动。用法: sudo add-packages.sh 旧包 新包 软件包...
set -euo pipefail
IN=$(realpath -e "$1"); OUT=$(realpath -m "$2"); shift 2; [[ ! -e $OUT && $EUID = 0 ]]
W=$(mktemp -d /var/tmp/add-debs.XXXXXX); R=$W/root; mkdir $R
trap 'rm -rf --one-file-system "$W"' EXIT
T="--numeric-owner --xattrs --xattrs-include=*"
tar --zstd $T -C $R -xpf "$IN"
PK="$*" R=$R unshare -m bash -o pipefail -euc '
  mount --make-rprivate /; mount -t proc proc $R/proc; mount -t tmpfs tmpfs $R/run; mount -t tmpfs tmpfs $R/tmp
  mount --bind /dev $R/dev
  mkdir -p $R/run/apt; cp -L /etc/resolv.conf $R/run/resolv.conf
  had=0; [ -e $R/etc/resolv.conf ] || [ -L $R/etc/resolv.conf ] && had=1; [ $had = 1 ] && mv $R/etc/resolv.conf $R/run/resolv.old 2>/dev/null || :
  cp $R/run/resolv.conf $R/etc/resolv.conf
  [ ! -e $R/usr/sbin/policy-rc.d ]; printf "#!/bin/sh\nexit 101\n" > $R/usr/sbin/policy-rc.d; chmod 755 $R/usr/sbin/policy-rc.d
  M=https://mirrors.ustc.edu.cn
  printf "deb $M/debian trixie main\ndeb $M/debian trixie-updates main\ndeb $M/debian-security trixie-security main\n" > $R/run/sources.list
  O="-o Dir::Etc::sourcelist=/run/sources.list -o Dir::Etc::sourceparts=- -o Acquire::Languages=none -o APT::Install-Recommends=false"
  export DEBIAN_FRONTEND=noninteractive LC_ALL=C
  chroot $R apt-get $O update -qq
  X=; for d in man info lintian; do X="$X -o DPkg::Options::=--path-exclude=/usr/share/$d/*"; done
  X="$X -o DPkg::Options::=--path-exclude=/usr/share/doc/* -o DPkg::Options::=--path-include=/usr/share/doc/*/copyright -o DPkg::Options::=--path-exclude=/usr/share/locale/*"
  set -f; chroot $R apt-get $O $X install -y --no-upgrade $PK | grep -E "^(Setting up|The following NEW|  |[0-9]+ upgraded)" ; set +f
  chroot $R apt-get clean
  rm -f $R/etc/resolv.conf $R/usr/sbin/policy-rc.d; [ -e $R/run/resolv.old ] && mv $R/run/resolv.old $R/etc/resolv.conf || :
  rm -rf $R/var/lib/apt/lists/* $R/var/cache/apt/*.bin
'
tar --zstd $T --sort=name -C $R -cf "$OUT" .
sha256sum "$OUT"
