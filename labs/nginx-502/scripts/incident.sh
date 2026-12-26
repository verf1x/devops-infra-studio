#!/bin/sh
set -eu
sed -i 's/api-b:8000/api-b:8001/' /etc/nginx/conf.d/default.conf
nginx -t
nginx -s reload
sleep 1
