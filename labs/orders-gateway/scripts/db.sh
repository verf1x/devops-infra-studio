#!/bin/sh
set -eu
docker compose up -d --wait --wait-timeout 80 db
