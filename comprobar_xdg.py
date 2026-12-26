#!/usr/bin/env python3
"""Diagnóstico XDG 1.0.0 de solo lectura. No necesita Qt ni administrador."""
from pathlib import Path
import sys
from gfs.backend import GFSError
from gfs.i18n import tr, detail, initialize
from gfs.xdg import APP, base, directory


def main():
    initialize()
    if sys.argv[1:] == ["--paquete"]:
        from installer import SOURCE, manifest
        try:
            _, entries=manifest(SOURCE)
            print(tr('OK: paquete verificado por descriptor y SHA-256 ({0} archivos).', len(entries)))
            return 0
        except (GFSError,OSError,ValueError) as exc:
            print(tr('BLOQUEADO: {0}', detail(exc)))
            return 1
    errors=0
    print(tr('GEOFRONT 1.0.0 · comprobación XDG (solo lectura)'))
    for kind in ("data","config","state","applications","Dolphin"):
        try:
            if kind in ("data","config","state"):
                path=base(kind)/APP
                private=path
            else:
                path=base("data")/("applications" if kind=="applications" else "kio/servicemenus")
                private=None
            try:
                with directory(path,private_from=private):
                    print(tr('OK: {0}: {1}', kind, path))
            except FileNotFoundError:
                print(tr('OK: {0}: {1} aún no existe; antecesores existentes comprobados.', kind, path))
        except (GFSError,OSError,ValueError) as exc:
            print(tr('BLOQUEADO: {0}: {1}', kind, detail(exc)))
            errors+=1
    print(tr('No se han creado carpetas ni cambiado permisos.'))
    return 1 if errors else 0


if __name__=="__main__":
    raise SystemExit(main())
