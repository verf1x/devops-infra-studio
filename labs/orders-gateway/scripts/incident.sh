#!/bin/sh
set -eu
cd /opt/orders
test -z "$(ss -H -ltn 'sport = :18001')"
sed -i 's|127.0.0.1:8000;|127.0.0.1:18001;|' /etc/nginx/conf.d/orders.conf
nginx -t
systemctl reload nginx
for i in $(seq 1 10); do
    sleep 1
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 3 http://127.0.0.1:8080/orders/seed-1)
    if [ "$code" = 502 ]; then
        curl -fsS --max-time 3 http://127.0.0.1:8000/orders/seed-1 >/dev/null
        grep -q 'refused.*127.0.0.1:18001' /var/log/nginx/error.log
        exit 0
    fi
done
exit 1
