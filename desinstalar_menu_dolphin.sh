#!/bin/sh
# Doble clic desde Dolphin. En terminal: --cli; sin sesión gráfica también CLI.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ "${1:-}" = "--cli" ] || [ -z "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    exec python3 -B "$HERE/installer.py" menu-uninstall
fi
exec "$HERE/iniciar.sh" --gestionar --accion menu-uninstall
