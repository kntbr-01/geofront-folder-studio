#!/bin/sh
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ "${1:-}" = "--paquete" ]; then
    exec python3 -E -s -B "$HERE/comprobar_xdg.py" --paquete
fi
if [ "${1:-}" = "--xdg" ]; then
    exec python3 -E -s -B "$HERE/comprobar_xdg.py"
fi
if [ "${1:-}" = "--texto" ] || [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    exec "$HERE/iniciar.sh" --diagnostico
fi
exec "$HERE/iniciar.sh" --diagnostico-gui
