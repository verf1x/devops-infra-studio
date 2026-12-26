#!/usr/bin/env bash
set -eu
cd -- "$(dirname -- "$0")"
for cmd in python3 python; do
    if command -v "$cmd" >/dev/null && "$cmd" -c 'import sys; sys.exit(sys.version_info < (3,10))' 2>/dev/null; then
        exec "$cmd" -X utf8 lab.py "$@"
    fi
done
echo 'Python 3.10+ required' >&2
exit 2
