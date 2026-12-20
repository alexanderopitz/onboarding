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

# JSON audit logs for directory changes made THROUGH THE NETWORK (LDAP, RPC).
# The AD API writes locally to sam.ldb and does not show up here, so every
# group change in these logs happened outside the JML workflow -> detection rule.
# Shipped to Loki by Alloy (profile "siem"), see docs/detection.md.
AUDIT_DIR=/var/log/jml
mkdir -p "$AUDIT_DIR"
sed -i '/^\s*log level = /d' /etc/samba/smb.conf
sed -i "/^\[global\]/a\\	log level = 1 dsdb_json_audit:5@${AUDIT_DIR}/samba-dsdb.json dsdb_group_json_audit:5@${AUDIT_DIR}/samba-group.json dsdb_password_json_audit:5@${AUDIT_DIR}/samba-password.json auth_json_audit:3@${AUDIT_DIR}/samba-auth.json" /etc/samba/smb.conf

samba --foreground --no-process-group &
SAMBA_PID=$!

python3 /opt/ad-api/ad_api.py &
API_PID=$!

# If either process dies, the container exits (restart policy takes over)
wait -n "$SAMBA_PID" "$API_PID"
echo "[samba] A process exited - stopping container." >&2
exit 1
