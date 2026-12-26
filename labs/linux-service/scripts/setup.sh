#!/bin/sh
set -eu
mkdir -p /srv/studio
printf 'studio-ready' > /srv/studio/index.html
cat > /etc/systemd/system/studio-http.service <<'UNIT'
[Unit]
Description=Studio HTTP
After=network.target

[Service]
User=www-data
WorkingDirectory=/srv/studio
ExecStart=/usr/bin/python3 -m http.server 8080 --bind 127.0.0.1

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now studio-http.service
