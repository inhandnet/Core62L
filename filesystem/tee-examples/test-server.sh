#!/bin/bash
# Start a test server that asks every client for a certificate. Creates all test certificates.
# usage: bash test-server.sh ADDRESS_OF_THIS_COMPUTER
# HTTPS on this computer, port 8443. For tests on a trusted network only.
[ $# = 1 ] || { sed -n 3p "$0" | cut -c3-; exit 2; }
set -eo pipefail
umask 077
if [[ ! $1 =~ ^[0-9]+(\.[0-9]+){3}$ ]]; then echo "Enter the IPv4 address of this computer"; exit 2; fi
mkdir -p certs && cd certs || exit 1
# Keep the test identity across restarts. Never mix an old device with a new CA.
if [[ -e ca.key || -e ca.crt || -e device.key || -e device.crt ]]; then
    for f in ca.key ca.crt device.key device.crt; do
        [ -s "$f" ] || { echo "Incomplete certs folder. Start in a fresh copy of examples."; exit 1; }
    done
fi
trap 'echo "Cannot create certificates. Check OpenSSL 3 or newer and the computer IP."' ERR
new="-newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes" signed="-x509 -CA ca.crt -CAkey ca.key -extensions usr_cert"
[ -s ca.crt ] || openssl req -x509 $new -keyout ca.key -out ca.crt -days 3650 -subj "/CN=Test CA" \
	-addext "keyUsage=critical,keyCertSign,cRLSign" 2> /dev/null
[ -s device.crt ] || openssl req $signed $new -keyout device.key -out device.crt -days 365 -subj "/CN=device-01" \
	-addext "extendedKeyUsage=clientAuth" 2> /dev/null
openssl req $signed $new -keyout server.key -out server.crt -days 365 -subj "/CN=test-server" \
	-addext "extendedKeyUsage=serverAuth" -addext "subjectAltName=IP:$1" 2> /dev/null
openssl verify -CAfile ca.crt -purpose sslclient device.crt >/dev/null
openssl verify -CAfile ca.crt -purpose sslserver -verify_ip "$1" server.crt >/dev/null
trap - ERR
echo "For the device:  certs/device.key  certs/device.crt  certs/ca.crt"
echo "HTTPS server:    https://$1:8443/"
echo "Waiting for the device. Stop with Ctrl+C."
openssl s_server -accept "$1:8443" -cert server.crt -key server.key -CAfile ca.crt -Verify 1 -verify_return_error -www 2>&1 |
	sed -un 's/^depth=0 .*CN *= */Accepted device: /p; s/.*peer did not return a certificate.*/Refused: no certificate/p; s/^verify error:.*:/Refused: /p; s/.*Address already in use.*/Port 8443 is already in use/p'
