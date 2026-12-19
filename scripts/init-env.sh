#!/usr/bin/env bash
# Erzeugt .env aus .env.example und ersetzt alle CHANGE_ME durch zufaellige Secrets.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ -f .env ]; then echo ".env existiert bereits - nichts geaendert."; exit 0; fi

secret() { printf 'Aa1-%s' "$(LC_ALL=C tr -dc 'A-HJ-NP-Za-km-z2-9' </dev/urandom | head -c 32)"; }

while IFS= read -r line || [ -n "$line" ]; do
  if [[ "$line" =~ ^([A-Z0-9_]+)=CHANGE_ME$ ]]; then
    echo "${BASH_REMATCH[1]}=$(secret)"
  else
    echo "$line"
  fi
done < .env.example > .env
chmod 600 .env
echo ".env erzeugt (nicht committen!)."
