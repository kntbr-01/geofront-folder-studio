#!/bin/sh
# Doble clic desde Dolphin. En terminal: --cli; sin sesión gráfica también CLI.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ "${1:-}" = "--cli" ] || [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    "$HERE/iniciar.sh" --comprobar-qt
    exec python3 -B "$HERE/installer.py" install
fi
exec "$HERE/iniciar.sh" --gestionar --accion install
