#!/bin/sh
set -eu
sudo sed -i 's|127.0.0.1:18001;|127.0.0.1:8000;|' /etc/nginx/conf.d/orders.conf
sudo nginx -t
sudo systemctl reload nginx
sleep 1
curl -fsS --max-time 3 http://127.0.0.1:8080/orders/seed-1
