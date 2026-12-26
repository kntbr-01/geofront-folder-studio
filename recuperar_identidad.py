#!/usr/bin/env python3
"""Revisión/migración de identidad histórica GEOFRONT (sin modificar iconos)."""
from gfs.i18n import tr, detail, initialize
import argparse
import json
from pathlib import Path
import sys
from gfs.backend import GFSError, LabBackend
from gfs.beta import BetaBackend
from gfs.migration import migrate

def main():
    initialize()
    p=argparse.ArgumentParser(description=tr(__doc__))
    p.add_argument("--modo", choices=("beta","laboratorio"), required=True)
    p.add_argument("--lab-root", type=Path, default=Path.home()/"GFS-PRUEBA")
    p.add_argument("--confirmar", metavar="HUELLA", help=tr("Confirma el informe tras verificar mismo volumen y rutas."))
    args=p.parse_args()
    try:
        engine=BetaBackend() if args.modo=="beta" else LabBackend(args.lab_root)
        result=migrate(engine,args.confirmar)
    except (GFSError,OSError,ValueError) as exc:
        print(tr('DETENIDO: {0}\nNo editar el journal ni borrar copias. Solicita revisión.', detail(exc)),file=sys.stderr)
        return 2
    print(detail(result["status"]))
    if "token" not in result:
        return 0
    print(tr('Raíz histórica:'),result["old_root"],tr('· actual:'),result["current_root"])
    print(tr('Volumen y objeto actuales:'),json.dumps(result["stable_root"],ensure_ascii=False))
    for f in result["folders"]:
        print(tr('- {0} · {1} operaciones · inodo {2}', f['ruta'], f['operaciones'], f['inodo']))
        print(tr('  Activo: {0} | icono actual: {1!r} | original activo: {2!r}', tr('SÍ') if f['activo'] else tr('NO'), f['icono_actual'], f['icono_original']))
    if args.confirmar is None:
        print(tr('\nV1 no guardó UUID/subvolumen/generación antiguos: no se puede demostrar retrospectivamente el origen.'))
        print(tr('Confirma SOLO si reconoces todas las rutas y estados y sabes que es el mismo volumen/subvolumen; no si restauraste una instantánea, clonaste o moviste datos.'))
        print(tr('No se ha cambiado el journal. Para confirmar, repite el comando con:'))
        print("--confirmar "+result["token"])
    else:
        print(tr('Copia íntegra del journal antiguo:'),result["archive"])
        print(tr('Abre GEOFRONT 1.0.0, vuelve a seleccionar los destinos y usa Restaurar.'))
    return 0

if __name__=="__main__":
    sys.exit(main())
