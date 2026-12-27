#!/bin/bash
set -euo pipefail
docker compose up -d --wait --wait-timeout 90 api
docker compose up -d prometheus grafana
for i in $(seq 1 60); do
    if curl -fsS --max-time 2 http://127.0.0.1:3000/api/health >/dev/null &&
       curl -fsS --max-time 2 http://127.0.0.1:9090/-/ready >/dev/null; then
        sleep 4
        install -m 644 orders.conf /etc/nginx/conf.d/orders.conf
        nginx -t
        systemctl start nginx
        exit 0
    fi
    sleep 1
done
exit 1
