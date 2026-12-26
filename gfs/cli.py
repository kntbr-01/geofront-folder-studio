"""Consola de laboratorio; los casos de uso no dependen de ella."""
from __future__ import annotations
from .i18n import tr, detail, initialize

import argparse
import json
import sys
import uuid
from pathlib import Path

from . import __version__
from .backend import LabBackend, GFSError
from .desktop_entry import FormatError
from .designs import Design, SHAPES, SYMBOLS, PALETTE
from .icons import design_asset, import_file


def design_options(p):
    p.add_argument("--shape", choices=SHAPES, help=tr('Forma (por defecto clasica).'))
    p.add_argument("--color", help=tr("Nombre de paleta o '#RRGGBB' (por defecto ambar)."))
    p.add_argument("--symbol", choices=SYMBOLS, help=tr('Símbolo (por defecto ninguno).'))
    p.add_argument("--symbol-color", help=tr("auto, nombre de paleta o '#RRGGBB'."))


def design(args):
    return Design(args.shape or "clasica",args.color or "ambar",args.symbol or "ninguno",
                  args.symbol_color or "auto")


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="gfs.py",
        description=tr('GEOFRONT Folder Studio 1.0.0 — motor local de laboratorio KDE.'),
        epilog=tr('Solo GFS-PRUEBA y sus subcarpetas explícitas. Nunca sudo. F5 en Dolphin después de aplicar/restaurar.'))
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--lab-root", default=str(Path.home() / "GFS-PRUEBA"),
                   help=tr('Ruta absoluta de GFS-PRUEBA (por defecto ~/GFS-PRUEBA).'))
    p.add_argument("--json", action="store_true", help=tr('Salida estructurada para pruebas.'))
    cmds = p.add_subparsers(dest="command", required=True)
    i = cmds.add_parser("inspect", help=tr('Inspeccionar sin escribir.'))
    i.add_argument("folders", nargs="*", help=tr('Destinos relativos a GFS-PRUEBA o rutas absolutas.'))
    a = cmds.add_parser("apply", help=tr('Planificar y aplicar con --yes un icono de tema o importado.'))
    a.add_argument("--icon", required=True, help=tr('Nombre del tema o ruta absoluta a SVG/PNG/ICO; copia saneada en laboratorio.'))
    a.add_argument("--yes", action="store_true", help=tr('Confirmar escritura.'))
    a.add_argument("folders", nargs="*", help=tr('Sin destinos, se usa GFS-PRUEBA.'))
    a = cmds.add_parser("apply-design", help=tr('Planificar y aplicar diseño generado con --yes.'))
    design_options(a)
    a.add_argument("--yes", action="store_true", help=tr('Confirmar escritura.'))
    a.add_argument("folders", nargs="*", help=tr('Sin destinos, se usa GFS-PRUEBA.'))
    g = cmds.add_parser("generate", help=tr('Generar y guardar SVG local sin aplicarlo.'))
    design_options(g)
    g.add_argument("--yes", action="store_true", help=tr('Confirmar copia al almacén; sin --yes solo calcular.'))
    imp = cmds.add_parser("import", help=tr('Validar y guardar icono local sin aplicarlo.'))
    imp.add_argument("file", help=tr('Ruta absoluta del SVG/PNG/ICO.'))
    imp.add_argument("--yes", action="store_true", help=tr('Confirmar copia al almacén; sin --yes solo validar.'))
    pv = cmds.add_parser("preview", help=tr('Crear HTML local con vista de diseño o archivo, sin aplicar.'))
    design_options(pv)
    pv.add_argument("--file", help=tr('Ruta absoluta alternativa a SVG/PNG/ICO.'))
    pv.add_argument("--yes", action="store_true", help=tr('Confirmar guardado del HTML dentro de GFS-PRUEBA.'))
    cmds.add_parser("catalog", help=tr('Consultar biblioteca sin escribir.'))
    r = cmds.add_parser("restore", help=tr('Recuperar el primer original de cada destino.'))
    r.add_argument("--yes", action="store_true", help=tr('Confirmar restauración.'))
    r.add_argument("folders", nargs="*", help=tr('Sin destinos, se usa GFS-PRUEBA.'))
    cmds.add_parser("history", help=tr('Consultar el historial privado.'))
    rc = cmds.add_parser("recover", help=tr('Reconciliar una operación pendiente sin reescribir .directory.'))
    rc.add_argument("--yes", action="store_true", help=tr('Confirmar actualización del journal y limpieza de temporales propios.'))
    return p


def emit(value: dict | list, output_json: bool) -> None:
    if output_json:
        print(json.dumps(value, ensure_ascii=False))
        return
    if isinstance(value, list):
        if not value:
            print(tr('No hay operaciones.'))
        for row in value:
            emit(row, False)
        return
    if "error" in value:
        print(tr('ERROR · {0}: {1}', value.get('folder', ''), detail(value['error'])))
    elif "phase" in value:
        print(f"{value['time']} · {value['kind']} · {value['relative']} · {value['phase']} · {value['id'][:8]}")
    elif "icon" in value:
        print(tr('{0}: Icon actual = {1}', value['folder'], value['icon'] if value['icon'] is not None else tr('(predeterminado)')))
        if value.get("proposed") is not None:
            print(tr('  Propuesto = {0} · {1}', value['proposed'], tr('cambiaría') if value['would_change'] else tr('sin cambios')))
    elif "format" in value:
        print(f"{detail(value['status'])} · {value['format']} · {value['width']}×{value['height']} px")
        if "path" in value:
            print(value["path"])
        print(f"SHA-256: {value['sha256']}")
    else:
        print(f"{detail(value.get('status', ''))} · {value.get('folder', '')}")


def main(argv: list[str] | None = None) -> int:
    initialize()
    p = parser()
    args = p.parse_args(argv)
    errors = (GFSError, FormatError, OSError, ValueError)
    if args.command=="catalog":
        catalog={"formas":{k:v[0] for k,v in SHAPES.items()},"colores":PALETTE,
                 "simbolos":{k:v[0] for k,v in SYMBOLS.items()}}
        if args.json:
            print(json.dumps(catalog,ensure_ascii=False))
        else:
            for k,items in catalog.items():
                print(tr(k).upper())
                for key,val in items.items(): print(f"  {key:14} {tr(val)}")
        return 0
    try:
        engine = LabBackend(args.lab_root)
        if args.command == "history":
            emit(engine.history(), args.json)
            return 0
        if args.command == "recover":
            if not args.yes:
                p.error(tr('recover requiere --yes; no reescribe .directory, pero actualiza journal.'))
            records = engine.recover()
            emit(records, args.json)
            return int(any(r["status"] == "Conflict" for r in records))
        if args.command in ("import","generate","preview"):
            if args.command=="import":
                asset=import_file(args.file)
            elif args.command=="preview" and args.file:
                if any((args.shape,args.color,args.symbol,args.symbol_color)):
                    p.error(tr('preview --file no puede combinarse con parámetros de diseño.'))
                asset=import_file(args.file)
            else:
                asset=design_asset(design(args))
            if args.command=="preview":
                result=engine.preview(asset,confirm=args.yes)
            else:
                result=engine.store_icon(asset,confirm=args.yes)
            emit(result,args.json)
            if not args.json and not args.yes:
                print(tr('Simulación: ningún archivo escrito. Añade --yes para guardar.'))
            return 0
        selected_icon=design_asset(design(args)) if args.command=="apply-design" else getattr(args,"icon",None)
        # Importar una vez por lote; un nombre de tema no requiere importación.
        if args.command=="apply" and selected_icon is not None:
            from .backend import THEME_RX
            if not THEME_RX.fullmatch(selected_icon):
                selected_icon=import_file(selected_icon)
    except errors as exc:
        emit({"error": str(exc), "folder": args.lab_root}, args.json)
        return 1
    targets = args.folders or [None]
    results = []
    seen = set()
    batch = uuid.uuid4().hex
    for target in targets:
        try:
            rel = engine.relative(target)
            if rel in seen:
                results.append({"folder": str(engine.root / rel), "status": "Duplicado omitido"})
                continue
            seen.add(rel)
            if args.command == "inspect":
                result = engine.inspect(target)
            elif args.command in ("apply","apply-design"):
                plan = engine.inspect(target, selected_icon)
                if args.yes:
                    result = engine.apply(target, selected_icon, expected_revision=plan["revision"],
                                          expected_icon=plan["proposed"],batch=batch)
                    result["icon_path"]=plan["proposed"]
                else:
                    result = plan
            else:
                if not args.yes:
                    result = {"folder": str(engine.root / rel), "status": "Solo confirmación; añade --yes para restaurar"}
                else:
                    result = engine.restore(target, batch=batch)
            results.append(result)
        except errors as exc:
            results.append({"folder": str(target or args.lab_root), "error": str(exc)})
    emit(results, args.json)
    if not args.json and args.command in ("apply","apply-design","restore"):
        print(tr('F5 en Dolphin para actualizar. No se ha modificado el tema global.')
              if args.yes else tr('Simulación: no se ha escrito ningún archivo. Usa --yes para confirmar.'))
    return int(any("error" in row for row in results))


if __name__ == "__main__":
    sys.exit(main())
