#!/bin/sh
# Thin wrapper: ./init.sh [TARGET] [options]  (see python3 starter/init.py --help)
exec python3 "$(dirname "$0")/starter/init.py" "$@"
