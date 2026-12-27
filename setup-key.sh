#!/bin/sh
set -eu
set +x
umask 077
unset PYTHONPATH PYTHONHOME
exec "$HOME/.local/share/openalex-literature/venv/bin/python" -I -B -X utf8 "$HOME/.agents/skills/openalex-literature/scripts/linux_support.py" "$@"
