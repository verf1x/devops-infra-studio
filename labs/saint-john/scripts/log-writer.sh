#!/bin/sh
set -eu
while :; do
    sleep 1
    printf 'Training event at %s\n' "$(date -u +%FT%TZ)"
done
