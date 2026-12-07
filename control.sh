#!/usr/bin/env bash
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
D=(sudo docker compose --env-file .env -f compose.cloud.yml -f .secrets/phone-compose.json)
case "${1:-status}" in
config) "${D[@]}" config --quiet ;;
build) "${D[@]}" build api speech ;;
start)
  "${D[@]}" up -d --wait db redis speech
  "${D[@]}" run --rm --no-deps api alembic upgrade head
  "${D[@]}" up -d --wait api
  ;;
seed)
  "${D[@]}" exec -T api python -c "$(cat catalog.py)" < cloud-phone/data/price.txt
  ;;
sync-prices)
  temp=$(mktemp cloud-phone/data/price.XXXXXX)
  trap 'rm -f "$temp"' EXIT
  "${D[@]}" exec -T api python -c "$(cat catalog.py)" sync < cloud-phone/data/price.txt > "$temp"
  test -s "$temp"
  cp -p cloud-phone/data/price.txt cloud-phone/data/price.txt.previous
  chmod 644 "$temp"
  mv -f "$temp" cloud-phone/data/price.txt
  echo 'Staging phone price list synchronized. Original voice project untouched.'
  ;;
admin)
  read -r -p 'Admin email: ' ADMIN_EMAIL
  read -r -p 'Admin full name: ' ADMIN_FULL_NAME
  read -r -s -p 'Admin password (at least 12 characters): ' ADMIN_PASSWORD; echo
  [[ ${#ADMIN_PASSWORD} -ge 12 ]] || { echo 'Password too short'; exit 1; }
  export ADMIN_EMAIL ADMIN_FULL_NAME ADMIN_PASSWORD
  python3 -c 'import json,os; print(json.dumps({k:os.environ[k] for k in ("ADMIN_EMAIL","ADMIN_FULL_NAME","ADMIN_PASSWORD")}))' | \
    "${D[@]}" exec -T api python -c 'import os,json,sys,asyncio; os.environ.update(json.load(sys.stdin)); from app.cli.create_admin import main; asyncio.run(main())'
  unset ADMIN_PASSWORD ADMIN_EMAIL ADMIN_FULL_NAME
  ;;
status)
  "${D[@]}" ps
  bind=$(sed -n 's/^WEB_BIND_IP=//p' .env)
  printf '\nDashboard: http://%s:7000/dashboard\nTelephony: http://%s:7000/telephony\n' "$bind" "$bind"
  if command -v curl >/dev/null; then curl -fsS --max-time 5 "http://$bind:7000/health/ready"; echo; fi
  ;;
logs) "${D[@]}" logs --tail=60 -f api speech ;;
phone-up)
  source=$(cat .secrets/source-dir)
  active=$(cd "$source" && sudo docker compose ps --status running -q sip voice) || { echo "Cannot verify original phone status"; exit 1; }
  if [[ -n "$active" ]]; then
    echo 'Existing voice or SIP still running. Refusing to register extension twice.'; exit 1
  fi
  # Verify the existing AudioSocket listeners are free. SIP bind/RTP is checked by Asterisk itself.
  if command -v ss >/dev/null && ss -ltnH | grep -Eq ':(9073|9074)[[:space:]]'; then
    echo 'Existing AudioSocket ports occupied. Refusing to start.'; exit 1
  fi
  "${D[@]}" --profile phone up -d --wait voice sip
  ;;
phone-logs) "${D[@]}" --profile phone logs --tail=60 -f voice sip ;;
phone-stop) "${D[@]}" --profile phone stop sip voice ;;
stop) "${D[@]}" --profile phone stop ;;
*) echo 'Usage: ./control.sh {config|build|start|seed|sync-prices|admin|status|logs|phone-up|phone-logs|phone-stop|stop}'; exit 2 ;;
esac
