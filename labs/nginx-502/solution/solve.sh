#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
project=$(python3 -c 'import json; print(json.load(open(".state/attempt.json"))["name"])')
docker compose -p "$project" -f infra/compose/compose.yaml exec -T nginx sh -se <<'EOF'
sed -i 's/api-b:8001/api-b:8000/' /etc/nginx/conf.d/default.conf
nginx -t
nginx -s reload
sleep 1
EOF
