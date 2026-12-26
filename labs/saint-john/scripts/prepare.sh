#!/bin/sh
set -eu
cd /lab-data
rm -f /run/ready
if [ ! -d original ]; then
    mkdir -m 700 original
    mkdir logs
    printf 'Saint John training journal\nTraining event at %s\n' "$(date -u +%FT%TZ)" > logs/events.log
    cp logs/events.log original/initial
    ln logs/events.log original/events.log
    chown learner:learner logs logs/events.log
fi

if [ ! -f original/stopped ]; then
    before=$(stat -c %s original/events.log)
    trap 'exit 0' TERM INT
    su -s /bin/sh learner -c 'exec /usr/local/bin/log-writer.sh' >> original/events.log &
    writer=$!
    while [ "$(stat -c %s original/events.log)" -eq "$before" ]; do
        kill -0 "$writer"
        sleep 0.1
    done
    touch /run/ready
    wait "$writer" || true
    touch original/stopped
fi
touch /run/ready
exec tail -f /dev/null
