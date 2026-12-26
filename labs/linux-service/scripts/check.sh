#!/bin/sh
set -eu
command -v curl >/dev/null && command -v systemctl >/dev/null || exit 2
# Bound the number of attempts even if the guest adjusts its wall clock.
for attempt in 1 2 3 4 5 6 7 8 9 10; do
    if systemctl is-active --quiet studio-http.service; then
        if reply=$(curl --noproxy '*' --max-time 1 -s -w ':%{http_code}' http://127.0.0.1:8080/) &&
           [ "$reply" = studio-ready:200 ]; then
            exit 0
        fi
    fi
    sleep 1
done
exit 1
