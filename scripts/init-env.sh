#!/usr/bin/env bash
# Creates .env from .env.example and replaces every CHANGE_ME with a random secret.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -f .env ]; then echo ".env already exists - nothing changed."; exit 0; fi

# "Aa1-" prefix guarantees upper/lower/digit/special (Samba complexity rules)
secret() { printf 'Aa1-%s' "$(LC_ALL=C tr -dc 'A-HJ-NP-Za-km-z2-9' </dev/urandom | head -c 32)"; }

while IFS= read -r line || [ -n "$line" ]; do
  if [[ "$line" =~ ^([A-Z0-9_]+)=CHANGE_ME$ ]]; then
    echo "${BASH_REMATCH[1]}=$(secret)"
  else
    echo "$line"
  fi
done < .env.example > .env
chmod 600 .env
echo ".env created (never commit it!)."
