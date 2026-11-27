#!/bin/sh
cd "$(dirname "$0")"
exec python3 lily_cut.py "$@"
