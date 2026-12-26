"""Entrada de Dolphin: argumentos independientes, rutas locales y ninguna escritura.
No resuelve symlinks, no abre recursos de red y no aplica iconos.
"""
from __future__ import annotations

import os
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote_to_bytes, urlsplit

from . import backend as b
from .beta import BATCH_MAX
from .xdg import base, from_home

@dataclass(frozen=True)
class ContextSelection:
    scope: str
    paths: tuple[Path, ...]

def _unsafe_text(value):
    return not isinstance(value,str) or not value or any(unicodedata.category(c).startswith("C") for c in value)

def local_path(value):
    """Aceptar ruta absoluta literal o URL file sin autoridad/consulta/fragmento.
    Un % de una ruta literal permanece literal. Una URL se descodifica una vez.
    """
    if _unsafe_text(value):
        raise b.GFSError("Dolphin: argumento vacío o con caracteres de control.")
    if value.startswith("/"):
        raw=value
    else:
        try:
            url=urlsplit(value)
            if (url.scheme!="file" or url.netloc or "?" in value or "#" in value
                    or re.search(r"%(?![0-9a-fA-F]{2})",url.path)):
                raise ValueError("solo file local")
            raw=unquote_to_bytes(url.path).decode("utf-8","strict")
        except (ValueError,UnicodeError) as exc:
            raise b.GFSError("Dolphin: solo rutas locales absolutas y URL file sin servidor.") from exc
    if _unsafe_text(raw) or not raw.startswith("/") or raw.startswith("//"):
        raise b.GFSError("Dolphin: ruta local absoluta no válida.")
    path=Path(raw)
    if ".." in path.parts:
        raise b.GFSError("Dolphin: no se permite '..' en la ruta.")
    return path

def selection(arguments, lab_root):
    """Validación léxica de toda la selección; sin filtrar silenciosamente."""
    if not arguments or len(arguments)>BATCH_MAX:
        raise b.GFSError(f"Dolphin: selecciona entre 1 y {BATCH_MAX} carpetas.")
    home=b._canonical_absolute(Path.home())
    lab=b._canonical_absolute(lab_root)
    xdg=[base(k) for k in ("data","state","config")]
    result=[]
    scopes=set()
    for arg in arguments:
        p=local_path(arg)
        if p==home or not p.is_relative_to(home):
            raise b.GFSError(f"Dolphin: carpeta fuera de HOME o HOME mismo: {p}")
        if any(part.startswith(".") for part in p.relative_to(home).parts):
            raise b.GFSError(f"Dolphin: ruta oculta o reservada: {p}")
        if any(p.is_relative_to(x) or x.is_relative_to(p) for x in xdg):
            raise b.GFSError(f"Dolphin: datos/configuración XDG reservados: {p}")
        if lab.is_relative_to(home) and p.is_relative_to(lab):
            scope="lab"
        else:
            scope="beta"
        scopes.add(scope)
        if p not in result:
            result.append(p)
    if len(scopes)!=1:
        raise b.GFSError("Dolphin: no mezcles destinos del laboratorio y de Beta. Selección completa rechazada.")
    return ContextSelection(scopes.pop(),tuple(result))

def verify_local(path):
    """También para laboratorio: no salir del montaje de HOME, ni seguir
    enlaces, ni admitir ancestros modificables por terceros. Devuelve identidad
    transitoria del destino que debe coincidir con la inspección del motor.
    """
    home=b._canonical_absolute(Path.home())
    if not path.is_relative_to(home) or path==home:
        raise b.GFSError("Destino contextual fuera de HOME.")
    root=b._open_dir_path(home)
    try:
        from .beta import _local
        _local(root)
        with from_home(root,home,path,scope="destino Dolphin") as fd:
            return b._identity(b._owned_dir(fd))
    finally:
        os.close(root)
