#!/bin/sh
set -eu
systemctl stop nginx || true
cd /opt/orders
if command -v docker >/dev/null && [ -f compose.yaml ]; then
    docker compose down --volumes --timeout 5
fi
