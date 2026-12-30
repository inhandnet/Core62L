#!/bin/bash
# Renew a device certificate. Approve its identity and permissions on the server first.
# usage: bash update-cert.sh KEY_NAME NEW_CERT CLIENT_CA CURRENT_CERT
set -euo pipefail
umask 077
[[ $# == 4 ]] || { sed -n '3s/^# //p' "$0"; exit 2; }
name=$1 new=$2 ca=$3 current=$4
fail() { echo "STOP: $1" >&2; exit 1; }
[[ $name =~ ^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$ && $name != transport ]] || fail "invalid key name"
[[ -f $current && ! -L $current && ! $new -ef $current ]] || fail "use separate files and a regular current certificate"
[[ -f $new && $(grep -c '^-----BEGIN ' "$new") == 1 ]] || fail "expected one PEM leaf certificate"
[[ $(grep -c '^-----BEGIN ' "$current") == 1 ]] || fail "keep intermediate certificates separate"
uri="pkcs11:token=device;object=$name;type=cert"
backup="$current.bak"
[[ ! -e $backup && ! -L $backup ]] || fail "archive $backup before another update"
tmp=$(mktemp -d -- "$(dirname -- "$current")/.update-cert.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
openssl x509 -in "$new" -out "$tmp/new"
openssl verify -no-CApath -no-CAstore -purpose sslclient -CAfile "$ca" "$tmp/new" >/dev/null ||
    fail "check the client CA, validity and purpose"
tee-key test "$name" "$tmp/new"
openssl x509 -in "$uri" -out "$tmp/old" || fail "cannot read current OP-TEE certificate"
openssl x509 -in "$current" | cmp -s - "$tmp/old" || fail "file and OP-TEE certificate differ"
cmp -s "$tmp/new" "$tmp/old" && fail "certificate unchanged"
# The token and the client file cannot be replaced in one transaction.
chmod --reference="$current" "$tmp/new"
ln -- "$tmp/old" "$backup" || fail "cannot create backup"
echo "Backup: $backup"
tee-key cert "$name" "$tmp/new" || fail "check OP-TEE and restore from $backup if needed"
openssl x509 -in "$uri" | cmp -s - "$tmp/new" ||
    fail "read-back failed; keep $backup and check OP-TEE"
mv -T -- "$tmp/new" "$current" || fail "OP-TEE updated, check the certificate file"
echo "Verified: OP-TEE = $current"
openssl x509 -in "$uri" -noout -serial -enddate
