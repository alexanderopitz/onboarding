#!/bin/sh
# Creates a self-signed certificate for the lab on first start (kept in a volume).
# Production: replace with a certificate from your CA or ACME (Let's Encrypt).
set -eu
CERT_DIR=/etc/nginx/certs
if [ ! -s "$CERT_DIR/lab.crt" ]; then
  echo "[proxy] Creating self-signed lab certificate (CN=localhost) ..."
  openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:prime256v1 -nodes -days 825 \
    -subj "/CN=localhost/O=JML Lab" \
    -addext "subjectAltName=DNS:localhost,IP:127.0.0.1" \
    -addext "basicConstraints=critical,CA:TRUE,pathlen:0" \
    -addext "keyUsage=critical,digitalSignature,keyCertSign" \
    -addext "extendedKeyUsage=serverAuth" \
    -keyout "$CERT_DIR/lab.key" -out "$CERT_DIR/lab.crt" 2>/dev/null
  chmod 600 "$CERT_DIR/lab.key"
fi
