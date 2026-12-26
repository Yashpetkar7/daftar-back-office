#!/usr/bin/env sh
# Start Daftar on macOS or Linux. Other commands: ./start.sh test | eval | data | check
exec python3 "$(dirname "$0")/scripts/start.py" "$@"
