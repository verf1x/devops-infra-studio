#!/bin/sh
set -eu
sudo -n systemctl enable --now studio-http.service
