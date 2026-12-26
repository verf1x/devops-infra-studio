#!/bin/sh
set -eu
pkill -TERM -f '^/bin/sh /usr/local/bin/log-writer.sh$'
