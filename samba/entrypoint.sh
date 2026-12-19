#!/bin/bash
# Provisioniert beim ersten Start eine Samba-AD-Domaene und startet danach
# Samba (DC) + AD-API. Konfiguration und Datenbank liegen im Volume /var/lib/samba.
set -euo pipefail

: "${SAMBA_REALM:?SAMBA_REALM fehlt}"
: "${SAMBA_DOMAIN:?SAMBA_DOMAIN fehlt}"
: "${SAMBA_ADMIN_PASSWORD:?SAMBA_ADMIN_PASSWORD fehlt}"

PRIVATE=/var/lib/samba/private
PERSIST="$PRIVATE/smb.conf.persist"

if [ ! -f "$PRIVATE/sam.ldb" ]; then
  echo "[samba] Provisioniere Domaene ${SAMBA_REALM} (${SAMBA_DOMAIN}) ..."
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
  echo "[samba] Provisionierung abgeschlossen."
else
  echo "[samba] Bestehende Domaene gefunden, ueberspringe Provisionierung."
  cp "$PERSIST" /etc/samba/smb.conf
fi

cp "$PRIVATE/krb5.conf" /etc/krb5.conf

samba --foreground --no-process-group &
SAMBA_PID=$!

python3 /opt/ad-api/ad_api.py &
API_PID=$!

# Faellt einer der beiden Prozesse aus, beendet sich der Container (restart policy greift)
wait -n "$SAMBA_PID" "$API_PID"
echo "[samba] Ein Prozess wurde beendet - Container stoppt." >&2
exit 1
