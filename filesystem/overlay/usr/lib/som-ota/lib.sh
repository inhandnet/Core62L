# Shared helpers for the OTA glue (framework 4.x / 5.3). POSIX sh.

FW_CFG=/run/som/fw_env.config

# Value of kernel parameter $1 (empty if absent, the last one wins). These
# helpers run on every boot while the single CPU is busy: shell builtins only.
cmdline_arg() {
	local line a v=
	read -r line < /proc/cmdline
	for a in $line; do
		case "$a" in "$1"=*) v="${a#*=}" ;; esac
	done
	echo "$v"
}

# Block device of the boot medium, from som.bootdev=mmcN.
boot_disk() {
	local n
	n="$(cmdline_arg som.bootdev)"
	case "$n" in mmc[0-9]) echo "mmcblk${n#mmc}" ;; *) return 1 ;; esac
}

# Device node of the GPT partition named $1 on the boot medium.
part() {
	local disk u k v dev name
	disk="$(boot_disk)" || return 1
	for u in /sys/class/block/"$disk"p*/uevent; do
		[ -e "$u" ] || continue
		dev= name=
		while IFS='=' read -r k v; do
			case "$k" in DEVNAME) dev="$v" ;; PARTNAME) name="$v" ;; esac
		done < "$u"
		if [ "$name" = "$1" ]; then
			echo "/dev/$dev"
			return 0
		fi
	done
	return 1
}

# Redundant environment offsets in layout/layout.toml.
BOOTCTL_OFFSET=0x40000
BOOTCTL_OFFSET_REDUND=0x60000
env_get() {
	fw_printenv -c "$FW_CFG" -n "$1" 2>/dev/null
}

# Write the KEY=VALUE lines read from stdin in one redundant-environment write.
# libubootenv 0.3.5 ignores "KEY VALUE" lines silently, so always use '='.
env_write() {
	fw_setenv -c "$FW_CFG" -s -
}

other_slot() {
	[ "$1" = A ] && echo B || echo A
}

# True when slot $1 is bootable and confirmed.
slot_confirmed() {
	[ "$(env_get "BOOT_$1_BOOTABLE")" = 1 ] && [ "$(env_get "BOOT_$1_SUCCESSFUL")" = 1 ]
}

# Where the clock of an audit record came from (security.md C6.2): ntp when
# the kernel time is synchronized (STA_UNSYNC clear; chrony clears it), rtc when
# this boot took the time from a valid RTC (kernel hctosys confirmed at boot), unset
# otherwise (the clock started at the firmware build time).
audit_clock() {
	local status
	status="$(busybox adjtimex 2>/dev/null | awk '$1 == "status:" { print $2; exit }')"
	if [ -n "$status" ] && [ "$((status & 64))" = 0 ]; then
		echo ntp
	elif [ -e /run/som/clock-rtc ]; then
		echo rtc
	else
		echo unset
	fi
}

# Security audit record (framework 5.3, security.md C6): one line in
# /audit/som.log, also sent to the journal (and so to a log server when
# forwarding is set up). Records are rare and each is flushed; the log rotates
# at 1 MiB and keeps 16 files, all append-only (chattr +a: not removable or
# rewritable without first clearing the flag; the reliable protection is
# forwarding). Without /audit (degraded mode) only the journal copy is kept.
# Never fails: auditing must not break OTA or logins.
AUDIT_LOG=/audit/som.log
OTA_PENDING=/audit/.ota-pending
audit_log() {
	local line i
	logger -t som-audit -- "$*" 2>/dev/null || true
	grep -qs ' /audit ' /proc/mounts || return 0
	line="$(date -u +%Y-%m-%dT%H:%M:%SZ) boot=$(cut -c1-8 /proc/sys/kernel/random/boot_id) $* clock=$(audit_clock)"
	mkdir -p /run/som 2>/dev/null || true
	(
		umask 077
		flock 9 || exit 1
		if [ "$(stat -c %s "$AUDIT_LOG" 2>/dev/null || echo 0)" -ge 1048576 ]; then
			chattr -a "$AUDIT_LOG" "$AUDIT_LOG".* 2>/dev/null
			i=15
			while [ "$i" -ge 1 ]; do
				[ ! -e "$AUDIT_LOG.$i" ] || mv "$AUDIT_LOG.$i" "$AUDIT_LOG.$((i + 1))"
				i=$((i - 1))
			done
			mv "$AUDIT_LOG" "$AUDIT_LOG.1"
			rm -f "$AUDIT_LOG.16"
			chattr +a "$AUDIT_LOG".* 2>/dev/null
		fi
		printf '%s\n' "$line" >> "$AUDIT_LOG"
		chattr +a "$AUDIT_LOG" 2>/dev/null
		sync "$AUDIT_LOG"
	) 9>/run/som/audit.lock 2>/dev/null || true
}

# Version of the running system (from the verified rootfs).
system_version() {
	sed -n 's/^SOM_VERSION=//p' /run/som/lower/etc/som-release 2>/dev/null || true
}

# A setting of the OTA policy (security.md C4) from the running system's
# security layer, through its read-only mount: copies of ota.conf in the
# writable layer have no effect. Read with sed, never executed.
SECURITY_LAYER=/run/som/layers/security
ota_setting() {
	sed -n "s/^$1=//p" "$SECURITY_LAYER/etc/som/ota.conf" 2>/dev/null | tail -n 1 | tr -d '"'
}

# Sortable key of a system version VX.Y.Z[-suffix] (sort -V); a suffix marks a
# pre-release of X.Y.Z, older than X.Y.Z itself. Empty when $1 is not a version.
version_key() {
	printf '%s\n' "$1" | sed -n \
		-e 's/^V\{0,1\}\([0-9]\{1,9\}\)\.\([0-9]\{1,9\}\)\.\([0-9]\{1,9\}\)$/\1.\2.\3.1/p' \
		-e 's/^V\{0,1\}\([0-9]\{1,9\}\)\.\([0-9]\{1,9\}\)\.\([0-9]\{1,9\}\)-\([0-9A-Za-z.]\{1,\}\)$/\1.\2.\3.0.\4/p'
}

# True when version $1 is older than version $2. A $1 that is not a version
# counts as older (callers check $2 first).
version_older() {
	local a b
	a="$(version_key "$1")"
	b="$(version_key "$2")"
	[ -n "$a" ] || return 0
	[ "$a" != "$b" ] && [ "$(printf '%s\n%s\n' "$a" "$b" | sort -V | head -n 1)" = "$a" ]
}

# Write files $2... of directory $1 into the loader FAT of the boot medium
# (framework 3.2.1): all as *.NEW, read back after a remount (data and FAT
# metadata, without any cached copy), then renamed one by one in the given
# order. A power loss leaves complete old or new files.
loader_write() (
	src="$1"
	shift
	dev="$(part loader)" || exit 1
	mnt="$(mktemp -d /run/som/loader-mnt.XXXXXX)" || exit 1
	trap 'umount "$mnt" 2>/dev/null; rmdir "$mnt"' EXIT
	mount -t vfat "$dev" "$mnt" || exit 1
	for f; do
		cp "$src/$f" "$mnt/$f.NEW" || exit 1
	done
	umount "$mnt" && blockdev --flushbufs "$dev" && mount -t vfat "$dev" "$mnt" || exit 1
	for f; do
		cmp -s "$src/$f" "$mnt/$f.NEW" || { echo "loader: read-back of $f failed" >&2; exit 1; }
	done
	for f; do
		mv "$mnt/$f.NEW" "$mnt/$f" && sync || exit 1
	done
)

# Lock (security.md C2.2): EFUSE.BIN, the unmodified keywriter-lite data, in
# the loader FAT; EFUSE_REQ in bootctl: 0 none, 1 burn at the next boot of a
# confirmed slot, 2 installed with a firmware (lock OTA, customer factory
# image): armed (set to 1, then a reboot) once that firmware is confirmed.
# U-Boot burns only after its own checks and refuses the TI default custMpk,
# whose private key is public.
TI_DEFAULT_SMPKH=1f6002b07cd9b0b7c47d9ca8d1aae57b8e8784a12f636b2b760d7d98a18f189760dfd0f23e2b0cb10ec7edc7c6edac3d9bdfefe0eddc3fff7fe9ad875195527d

# SHA-512 (hex) of the public key (DER SubjectPublicKeyInfo) that signs the
# tiboot3.bin $1: the SMPKH value the ROM checks once the device is locked.
loader_key_hash() {
	local pem
	pem="$(openssl x509 -inform DER -in "$1" -pubkey -noout 2>/dev/null)" && [ -n "$pem" ] || return 1
	printf '%s\n' "$pem" | openssl pkey -pubin -outform DER 2>/dev/null | sha512sum | cut -d' ' -f1
}

# SMPKH (hex) in the keywriter-lite data $1, after the same checks as U-Boot
# (keywriter_smpkh() in startup.c); fails with the reason on stderr.
efuse_blob_key() {
	python3 -I - "$1" <<'EOF'
import hashlib, struct, sys
def bad(why):
    sys.exit(why)
try:
    b = open(sys.argv[1], "rb").read()
except OSError as e:
    bad(e.strerror)
if not 8 + 20 + 64 <= len(b) <= 3 * 4096:
    bad("size %d is not that of keywriter-lite data" % len(b))
w0, w1, h8, payload = struct.unpack_from("<IIHH", b, 0)
command = struct.unpack_from("<I", b, 16)[0]
if (w0, w1, h8, b[12], b[13]) != (1, 0x9045, 0x9012, 0, 1) or len(b) != 8 + 20 + payload + 64:
    bad("not keywriter-lite data")
if not ((command <= 1 and payload == 544) or (command == 2 and payload == 80)):
    bad("keywriter-lite data without SMPKH")
f = 28 + (0 if command == 2 else 20)
if struct.unpack_from("<I", b, f)[0] != 0x1234 or b[f + 4] != 0x5A:
    bad("keywriter-lite data without SMPKH")
if hashlib.sha512(b[8:28 + payload]).digest() != b[28 + payload:]:
    bad("keywriter-lite checksum mismatch")
print(b[f + 8:f + 72].hex())
EOF
}

# Check the keywriter-lite data $1 against the tiboot3.bin $2 that will run:
# prints its SMPKH, or fails with the reason on stderr.
efuse_check() {
	local key loader
	key="$(efuse_blob_key "$1")" || return 1
	loader="$(loader_key_hash "$2")" || { echo "cannot read the signing key of the loader" >&2; return 1; }
	if [ "$key" != "$loader" ]; then
		echo "EFUSE.BIN holds key $(printf '%.16s' "$key"), the loader is signed with key $(printf '%.16s' "$loader")" >&2
		return 1
	fi
	if [ "$key" = "$TI_DEFAULT_SMPKH" ]; then
		echo "EFUSE.BIN holds the TI default key, whose private key is public" >&2
		return 1
	fi
	echo "$key"
}
