#!/bin/bash
# On first start, provisions a Samba AD domain; afterwards starts Samba (DC)
# and the AD API. Configuration and database live in the /var/lib/samba volume.
set -euo pipefail

: "${SAMBA_REALM:?SAMBA_REALM is missing}"
: "${SAMBA_DOMAIN:?SAMBA_DOMAIN is missing}"
: "${SAMBA_ADMIN_PASSWORD:?SAMBA_ADMIN_PASSWORD is missing}"

PRIVATE=/var/lib/samba/private
PERSIST="$PRIVATE/smb.conf.persist"

if [ ! -f "$PRIVATE/sam.ldb" ]; then
  echo "[samba] Provisioning domain ${SAMBA_REALM} (${SAMBA_DOMAIN}) ..."
  rm -f /etc/samba/smb.conf
  samba-tool domain provision \
    --server-role=dc \
    --use-rfc2307 \
    --dns-backend=SAMBA_INTERNAL \
    --realm="${SAMBA_REALM}" \
    --domain="${SAMBA_DOMAIN}" \
    --adminpass="${SAMBA_ADMIN_PASSWORD}" \
    --host-name="$(hostname -s)" \
    --option="dns forwarder = ${SAMBA_DNS_FORWARDER:-1.1.1.1}"
  cp /etc/samba/smb.conf "$PERSIST"
  echo "[samba] Provisioning complete."
else
  echo "[samba] Existing domain found, skipping provisioning."
  cp "$PERSIST" /etc/samba/smb.conf
fi

cp "$PRIVATE/krb5.conf" /etc/krb5.conf

samba --foreground --no-process-group &
SAMBA_PID=$!

python3 /opt/ad-api/ad_api.py &
API_PID=$!

# If either process dies, the container exits (restart policy takes over)
wait -n "$SAMBA_PID" "$API_PID"
echo "[samba] A process exited - stopping container." >&2
exit 1
