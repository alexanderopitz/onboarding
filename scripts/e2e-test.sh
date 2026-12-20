#!/usr/bin/env bash
# End-to-end test of the whole lab with assertions (used by CI, also runs locally).
#
#   ./scripts/e2e-test.sh
#
# Expects a running stack (docker compose up -d --build) and a .env. Uses unique
# employee IDs, so it can run repeatedly against the same stack. Exit code 0 = all
# checks passed. Covers: joiner/mover/leaver, idempotency, input validation,
# webhook security (HMAC, replay, timestamp, TLS), one-time password links,
# four-eyes approval (profile "full") and detection (profile "siem").
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
export MSYS_NO_PATHCONV=1   # Git Bash on Windows: do not rewrite container paths

env_value() { grep "^$1=" .env | cut -d= -f2- || true; }
SECRET=$(env_value JML_HMAC_SECRET)
GW="https://localhost:$(env_value WEBHOOK_HOST_PORT | grep . || echo 8443)"
ZM="http://localhost:$(env_value ZAMMAD_HOST_PORT | grep . || echo 8080)"
ZAMMAD_ADMIN="$(env_value ZAMMAD_ADMIN_EMAIL | grep . || echo admin@lab.internal):$(env_value ZAMMAD_ADMIN_PASSWORD)"
PROFILES=",${COMPOSE_PROFILES:-$(env_value COMPOSE_PROFILES)},"   # env var wins, like in docker compose
CERT=certs/webhook-gateway.crt
WORK=$(mktemp -d .e2e.XXXXXX)   # relative: works for Linux and Windows-native curl
trap 'rm -rf "$WORK"' EXIT
# A Python that really runs (on Windows "python3" may be the Store placeholder)
PY=""
for c in python3 python "py -3"; do $c -c "pass" >/dev/null 2>&1 && { PY=$c; break; }; done
[ -n "$PY" ] || { echo "Python 3 is required"; exit 1; }

PASS=0; FAIL=0
ok()   { PASS=$((PASS + 1)); printf '  \033[32mPASS\033[0m %s\n' "$1"; }
bad()  { FAIL=$((FAIL + 1)); printf '  \033[31mFAIL\033[0m %s\n' "$1"; [ -n "${2:-}" ] && printf '       %s\n' "$2"; }
check() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1" "expected '$3', got '$2'"; fi; }
section() { printf '\n\033[1m%s\033[0m\n' "$1"; }
has_profile() { [[ "$PROFILES" == *",$1,"* ]]; }

mkdir -p certs
docker compose exec -T webhook-gateway cat /etc/nginx/certs/lab.crt > "$CERT"

# send <path> <json> [timestamp] [secret]  -> writes body to $WORK/body, echoes HTTP status
send() {
  local path=$1 json=$2 ts=${3:-$(date +%s)} key=${4:-$SECRET} sig
  printf '%s' "$json" > "$WORK/req.json"
  sig=$({ printf '%s.%s.' "$ts" "$path"; cat "$WORK/req.json"; } | openssl dgst -sha256 -hmac "$key" | sed 's/^.*= //')
  curl -sS --cacert "$CERT" -o "$WORK/body" -w '%{http_code}' -X POST "$GW$path" \
    -H 'Content-Type: application/json' -H "X-JML-Timestamp: $ts" -H "X-JML-Signature: v1=$sig" \
    --data-binary "@$WORK/req.json"
}
json() { $PY -c "import json,sys; d=json.load(open(sys.argv[1])); print(eval(sys.argv[2], {}, {'d': d}))" "$WORK/body" "$1"; }
ad_user() { docker compose exec -T samba-dc samba-tool user show "$1" --attributes="$2" 2>/dev/null; }
zammad() { curl -sS -u "$ZAMMAD_ADMIN" "$@"; }

RUN=$(date +%s)
EMP="E2E-$RUN"
FIRST="Zoë"; LAST="Weiß-Öztürk"           # transliteration: zoe.weiss-oeztuerk

# ---------------------------------------------------------------------------
section "Webhook gateway (TLS, HMAC, replay, rate limit)"
JOINER="{\"employeeId\":\"$EMP\",\"firstName\":\"$FIRST\",\"lastName\":\"$LAST\",\"department\":\"Finance\",\"jobTitle\":\"Accountant\",\"startDate\":\"2026-01-05\",\"managerEmail\":\"head.of.finance@lab.internal\"}"
check "unsigned request -> 401" "$(curl -s --cacert "$CERT" -o "$WORK/discard" -w '%{http_code}' -X POST "$GW/webhook/jml/joiner" -H 'Content-Type: application/json' -d '{}')" 401
check "wrong secret -> 401" "$(send /webhook/jml/joiner "$JOINER" "" "wrong-secret-0123456789abcdef")" 401
check "timestamp 10 min old -> 401" "$(send /webhook/jml/joiner "$JOINER" "$(( $(date +%s) - 600 ))")" 401
check "non-JSON content type -> 415" "$(curl -s --cacert "$CERT" -o "$WORK/discard" -w '%{http_code}' -X POST "$GW/webhook/jml/joiner" -d 'a=b')" 415
check "GET -> 405" "$(curl -s --cacert "$CERT" -o "$WORK/discard" -w '%{http_code}' "$GW/webhook/jml/joiner")" 405
check "n8n API not exposed -> 404" "$(curl -s --cacert "$CERT" -o "$WORK/discard" -w '%{http_code}' "$GW/rest/settings")" 404
check "TLS 1.1 refused" "$(curl -s --cacert "$CERT" --tls-max 1.1 -o /dev/null -w '%{http_code}' "$GW/health" 2>/dev/null)" 000
check "n8n webhook without internal token -> 403" \
  "$(curl -s -o "$WORK/discard" -w '%{http_code}' -X POST "http://localhost:$(env_value N8N_HOST_PORT | grep . || echo 5678)/webhook/jml/joiner" -H 'Content-Type: application/json' -d '{}')" 403

# ---------------------------------------------------------------------------
section "Joiner"
TS=$(date +%s)
check "joiner -> 201" "$(send /webhook/jml/joiner "$JOINER" "$TS")" 201
# fresh stack: zoe.weiss-oeztuerk; re-runs: collision suffix within 20 characters (zoe.weiss-oeztuer2 ...)
USER_NAME=$(json "d['username']")
if [[ "$USER_NAME" =~ ^zoe\.weiss-oeztue(rk[0-9]*|r?[0-9]+)$ ]] && [ ${#USER_NAME} -le 20 ]; then
  ok "username derived (umlauts, double name, collisions): $USER_NAME"
else
  bad "username derived" "got '$USER_NAME'"
fi
check "birthright groups" "$(json "','.join(sorted(d['groups']))")" "GG_All_Employees,GG_ERP_Accounting,GG_Finance,GG_VPN_Users"
JOINER_TICKET=$(json "d['ticket']['id']")
check "exact replay of the signed request -> 409" "$(send /webhook/jml/joiner "$JOINER" "$TS")" 409
check "same employee again (new signature) -> 409 idempotent" "$(send /webhook/jml/joiner "$JOINER")" 409
check "invalid input -> 400" "$(send /webhook/jml/joiner '{"employeeId":"x","firstName":"","department":"Nope"}')" 400
check "AD: account enabled in OU=Finance" \
  "$(ad_user "$USER_NAME" distinguishedName,userAccountControl | tr -d '\r' | grep -c '^distinguishedName: .*OU=Finance\|^userAccountControl: 512')" 2

if has_profile full; then
  zammad "$ZM/api/v1/ticket_articles/by_ticket/$JOINER_TICKET" > "$WORK/articles.json"
  LINK=$(grep -o 'http://localhost:[0-9]*/p/[A-Za-z0-9_-]*/r' "$WORK/articles.json" | head -1)
  if [ -n "$LINK" ]; then ok "ticket holds a one-time password link"; else bad "ticket holds a one-time password link"; fi
  if grep -q 'Initial password for' "$WORK/articles.json"; then bad "no password in the ticket"; else ok "no password in the ticket"; fi
  check "password link opens (retrieval step)" "$(curl -s -o "$WORK/discard" -w '%{http_code}' "$LINK")" 200
fi
if docker compose logs n8n 2>/dev/null | grep -qi 'initialPassword'; then bad "no password in n8n logs"; else ok "no password in n8n logs"; fi

# ---------------------------------------------------------------------------
section "Mover (revoke old access)"
check "mover -> 200" "$(send /webhook/jml/mover "{\"username\":\"$USER_NAME\",\"newDepartment\":\"IT\",\"newJobTitle\":\"Team Lead Service Desk\",\"managerEmail\":\"head.of.it@lab.internal\"}")" 200
check "old department groups revoked" "$(json "','.join(sorted(d['removed']))")" "GG_ERP_Accounting,GG_Finance"
check "new groups added" "$(json "','.join(sorted(d['added']))")" "GG_IT,GG_IT_Tools,GG_Team_Leads"
check "mover for Administrator -> 403" "$(send /webhook/jml/mover '{"username":"administrator","newDepartment":"IT","managerEmail":"x@lab.internal"}')" 403

PRIV="{\"username\":\"$USER_NAME\",\"newDepartment\":\"IT\",\"newJobTitle\":\"System Administrator\",\"managerEmail\":\"it.lead@lab.internal\"}"
check "privileged mover -> 200" "$(send /webhook/jml/mover "$PRIV")" 200
check "privileged group NOT granted directly" "$(ad_user "$USER_NAME" memberOf | grep -c GG_Server_Admins)" 0
if has_profile full; then
  section "Four-eyes approval"
  APPROVAL=$(json "d['pendingApproval']['ticket']['id']")
  check "approval ticket created" "$([ -n "$APPROVAL" ] && echo yes)" yes
  zammad -X PUT "$ZM/api/v1/tickets/$APPROVAL" -H 'Content-Type: application/json' -d '{"state":"approved"}' > /dev/null
  for _ in $(seq 1 30); do ad_user "$USER_NAME" memberOf | grep -q GG_Server_Admins && break; sleep 2; done
  check "approved by an approver -> group granted" "$(ad_user "$USER_NAME" memberOf | grep -c GG_Server_Admins)" 1
  check "audit log references the approval" \
    "$(docker compose exec -T samba-dc tail -n 5 /var/log/jml/audit.log | grep -c "\"approval\": {\"ticket\"")" 1

  send /webhook/jml/mover "{\"username\":\"$USER_NAME\",\"newDepartment\":\"IT\",\"newJobTitle\":\"Team Lead\",\"managerEmail\":\"head.of.it@lab.internal\"}" > /dev/null
  check "moving away revokes the privileged group" "$(ad_user "$USER_NAME" memberOf | grep -c GG_Server_Admins)" 0
  # requester approves their own request -> must be refused
  send /webhook/jml/mover "${PRIV/it.lead@lab.internal/admin@lab.internal}" > /dev/null
  SELF=$(json "d['pendingApproval']['ticket']['id']")
  zammad -X PUT "$ZM/api/v1/tickets/$SELF" -H 'Content-Type: application/json' -d '{"state":"approved"}' > /dev/null
  sleep 20
  check "self-approval (approver = requester) -> not granted" "$(ad_user "$USER_NAME" memberOf | grep -c GG_Server_Admins)" 0
fi

# ---------------------------------------------------------------------------
section "Leaver"
check "leaver -> 202" "$(send /webhook/jml/leaver "{\"username\":\"$USER_NAME\",\"lastDay\":\"2027-01-31\",\"managerEmail\":\"head.of.it@lab.internal\",\"immediate\":true}")" 202
for _ in $(seq 1 30); do ad_user "$USER_NAME" distinguishedName | grep -q 'OU=Disabled' && break; sleep 2; done
STATE=$(ad_user "$USER_NAME" distinguishedName,userAccountControl,memberOf | tr -d '\r')
check "account disabled (uac 514)" "$(echo "$STATE" | grep -c 'userAccountControl: 514')" 1
check "moved to OU=Disabled" "$(echo "$STATE" | grep -c 'distinguishedName: .*OU=Disabled')" 1
check "all groups removed" "$(echo "$STATE" | grep -c memberOf)" 0

# ---------------------------------------------------------------------------
if has_profile siem; then
  section "Detection (Loki + Grafana -> n8n -> ticket)"
  alert_tickets() {
    if has_profile full; then
      zammad "$ZM/api/v1/tickets/search?query=Security%20alert&limit=100" | grep -o 'Security alert: AD group membership' | wc -l
    else
      curl -sS "$ZM/" | grep -o 'Security alert: AD group membership' | wc -l
    fi
  }
  ALERTS_BEFORE=$(alert_tickets)
  docker compose exec -T samba-dc sh -c \
    "samba-tool group addmembers GG_Finance $USER_NAME -H ldap://dc1 -U \"Administrator%\$SAMBA_ADMIN_PASSWORD\"" > /dev/null
  # Grafana notifies once per firing alert (repeat_interval 4h): on a fresh stack
  # this creates a new ticket; on re-runs within 4 hours it may not.
  FOUND=0
  for _ in $(seq 1 40); do
    alert_tickets > "$WORK/n"
    [ "$(cat "$WORK/n")" -gt "$ALERTS_BEFORE" ] && { FOUND=1; break; }
    sleep 5
  done
  if [ "$FOUND" = 0 ]; then
    # re-run while the alert from an earlier run is still firing: verify the rule instead
    GP=$(env_value GRAFANA_ADMIN_PASSWORD)
    curl -sS -u "admin:$GP" "http://localhost:$(env_value GRAFANA_HOST_PORT | grep . || echo 3000)/api/prometheus/grafana/api/v1/alerts" > "$WORK/body"
    if [ "$(json "sum(1 for a in d['data']['alerts'] if a['labels']['alertname'].startswith('AD group membership') and a['state'] == 'Alerting')")" -ge 1 ]; then
      FOUND=1; echo "       (alert already firing from an earlier run - no new notification within repeat_interval)"
    fi
  fi
  check "out-of-band group change -> security alert" "$FOUND" 1
fi

# ---------------------------------------------------------------------------
section "Rate limiting (last, it uses up the burst)"
CODES=""
for _ in $(seq 1 40); do
  CODES+="$(curl -s --cacert "$CERT" -o "$WORK/discard" -w '%{http_code}' -X POST "$GW/webhook/jml/joiner" -H 'Content-Type: application/json' -d '{}') "
done
if [[ "$CODES" == *429* ]]; then ok "40 requests in a burst -> 429 Too Many Requests"; else bad "rate limit" "$CODES"; fi

printf '\n%s passed, %s failed\n' "$PASS" "$FAIL"
[ "$FAIL" -eq 0 ]
