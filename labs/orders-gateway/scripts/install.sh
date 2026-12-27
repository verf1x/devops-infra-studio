#!/bin/bash
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
sed -i 's|http://|https://|g' /etc/apt/sources.list.d/ubuntu.sources
apt-get -o Acquire::Retries=3 -o Acquire::Languages=none update -qq
apt-get -o Acquire::Retries=3 -o DPkg::Lock::Timeout=180 install -y --no-install-recommends \
    nginx=1.24.0-2ubuntu7.23 docker.io=29.1.3-0ubuntu3~24.04.2 docker-compose-v2=2.40.3+ds1-0ubuntu1~24.04.1
systemctl stop nginx
rm -f /etc/nginx/sites-enabled/default
systemctl enable --now docker
docker info >/dev/null
docker compose version
docker compose config -q
docker compose build api
docker compose pull db prometheus grafana
