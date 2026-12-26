#!/bin/sh
# Arranque de usuario. Preparación de paquetes solo mediante instalar.sh y aceptación explícita.
set -eu
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
if [ "$(id -u)" -eq 0 ]; then
    locale=${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}
    case "$locale" in C|C.*|POSIX|POSIX.*) locale=en ;; *) locale=${LANGUAGE:-}; locale=${locale%%:*}; locale=${locale:-${LC_ALL:-${LC_MESSAGES:-${LANG:-}}}} ;; esac
    case "$locale" in es|es_*|es-*|es.*|es@*) printf '%s\n' 'GEOFRONT: no ejecutar como administrador.' >&2 ;;
      *) printf '%s\n' 'GEOFRONT: do not run as administrator.' >&2 ;; esac
    exit 1
fi
cd "$HERE"
ulimit -c 0 2>/dev/null || :
if [ -x /usr/bin/python3 ]; then
    exec /usr/bin/python3 -E -s -B "$HERE/bootstrap.py" "$@"
fi
exec python3 -E -s -B "$HERE/bootstrap.py" "$@"
