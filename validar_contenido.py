#!/usr/bin/env python3
"""Crea y comprueba exclusivamente un banco ficticio GEOFRONT 0.2.
No personaliza iconos ni recorre carpetas del usuario. La app y esta
herramienta de pruebas se ejecutan sin sudo. El manifest se guarda aparte.
"""
from __future__ import annotations
from gfs.i18n import tr, detail, initialize

import argparse
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path

from gfs import backend as b
from gfs.beta import BetaBackend
from gfs.desktop_entry import parse, set_icon
from gfs.profile import encode, read_file, atomic

PREFIX = "GFS-02-VALIDACION-"
NAMES = ("GFS 02 A · documentos", "GFS 02 B · álbum", "GFS 02 C · ocultos")
BASELINE = "manifest-contenido.json"
LIMIT = 2 * 1024 * 1024
OPEN_DIR = b.DIR_FLAGS | os.O_NOATIME
SOURCE = Path(__file__).absolute().parent

def _attrs(fd):
    return {n:b._b64(os.getxattr(fd,n)) for n in sorted(os.listxattr(fd))}

def _stat_fields(st):
    return {"ino":st.st_ino,"mode":stat.S_IMODE(st.st_mode),"uid":st.st_uid,"gid":st.st_gid,
            "nlink":st.st_nlink,"mtime_ns":st.st_mtime_ns,"ctime_ns":st.st_ctime_ns,"atime_ns":st.st_atime_ns}

def capture_tree(fd, *, expected=None):
    """Solo árbol de pruebas. Nunca sigue enlaces ni abre ficheros especiales.
    No se incluye la .directory del destino, sí .directory de subcarpetas.
    Verificar expectativas antes de abrir entradas nuevas.
    """
    result={}
    def walk(current, prefix):
        st=os.fstat(current)
        row={**_stat_fields(st),"kind":"dir","xattrs":_attrs(current),"stable":b._stable(current)}
        if prefix == ".":
            # Crear/borrar .directory y temporales modifica fecha del padre.
            row.pop("mtime_ns");row.pop("ctime_ns");row.pop("atime_ns")
        result[prefix]=row
        with os.scandir(current) as entries:
            names=sorted(e.name for e in entries if not(prefix=="." and e.name==b.DOT))
        if expected is not None:
            prefix_path=Path(prefix)
            want={Path(x).name for x in expected if x!="." and Path(x).parent==prefix_path}
            if set(names)!=want:
                raise b.Conflict(f"Entradas distintas en {prefix}: faltan {sorted(want-set(names))}; sobran {sorted(set(names)-want)}")
        for name in names:
            rel=str(Path(prefix)/name)
            info=os.stat(name,dir_fd=current,follow_symlinks=False)
            if info.st_uid!=os.geteuid():
                raise b.GFSError(f"Entrada ajena en el banco: {rel}")
            if stat.S_ISDIR(info.st_mode):
                child=os.open(name,OPEN_DIR,dir_fd=current)
                try:
                    b._same_mount(fd,child)
                    if b._identity(info)!=b._identity(os.fstat(child)):
                        raise b.Conflict(f"Directorio sustituido: {rel}")
                    walk(child,rel)
                finally:
                    os.close(child)
            elif stat.S_ISREG(info.st_mode):
                f=os.open(name,b.READ_FLAGS,dir_fd=current)
                try:
                    b._same_mount(fd,f)
                    before=os.fstat(f)
                    if b._identity(before)!=b._identity(info):
                        raise b.Conflict(f"Archivo sustituido: {rel}")
                    if before.st_size>LIMIT:
                        raise b.GFSError(f"Archivo de prueba demasiado grande: {rel}")
                    data=b._read_all(f,LIMIT)
                    row={**_stat_fields(before),"kind":"file","size":len(data),
                         "sha256":hashlib.sha256(data).hexdigest(),"xattrs":_attrs(f),"stable":b._stable(f)}
                    if _stat_fields(os.fstat(f))!=_stat_fields(before) or b._identity(os.stat(name,dir_fd=current,follow_symlinks=False))!=b._identity(before):
                        raise b.Conflict(f"Archivo modificado al verificar: {rel}")
                    result[rel]=row
                finally:
                    os.close(f)
            elif stat.S_ISLNK(info.st_mode):
                row={**_stat_fields(info),"kind":"symlink","target":os.readlink(name,dir_fd=current)}
                # readlink puede modificar atime. No seguimos el enlace.
                row.pop("atime_ns");result[rel]=row
            else:
                # Solo pruebas automatizadas con FIFO. No se abre.
                row={**_stat_fields(info),"kind":"special","type":stat.S_IFMT(info.st_mode)}
                result[rel]=row
    walk(fd,".")
    return result

def _dot_original(snap):
    # La restauración recrea el archivo; no puede recuperar su inodo/ctime.
    if snap is None:
        return None
    return {k:v for k,v in snap.items() if k not in ("identity","stable_id","ctime_ns")}

def create_bank():
    engine=BetaBackend()
    with engine._root() as home:
        path=Path(tempfile.mkdtemp(prefix=PREFIX,dir=engine.root))
        with engine._target(home,engine.relative(path)) as top:
            marker={"schema":1,"root":str(path),"identity":b._stable(top),"targets":{}}
            for i,name in enumerate(NAMES):
                p=path/name;p.mkdir(mode=0o700)
                (p/"Subcarpeta").mkdir(mode=0o750)
                (p/"Documento ficticio.txt").write_text(f"Documento de prueba GEOFRONT 0.2 · {i}\n",encoding="utf-8")
                image=p/"Imagen de prueba.png";image.write_bytes((SOURCE/"assets/geofront-muestra.png").read_bytes())
                (p/".nota-oculta").write_bytes(b"oculto: conservar\x00\n")
                (p/"Subcarpeta"/"datos.json").write_bytes(b'{"prueba":true}\n')
                (p/"Subcarpeta"/".directory").write_bytes(b"[Desktop Entry]\nIcon=folder-green\nComment=No tocar subcarpeta\n")
                for f in (p/"Documento ficticio.txt",p/".nota-oculta",p/"Subcarpeta"/".directory"):
                    f.chmod(0o640)
                os.chmod(image,0o444)
                os.setxattr(p/"Documento ficticio.txt","user.geofront-test",b"conservar")
                os.setxattr(p,"user.geofront-test",b"carpeta")
                os.utime(p/"Documento ficticio.txt",ns=(1700000000000000000,1700000000123456789))
                if i != 0:
                    dot=p/b.DOT
                    dot.write_bytes(f"[Desktop Entry]\nIcon=folder-blue\nComment=Original {i}\n[Dolphin]\nViewMode=1\n".encode())
                    dot.chmod(0o640)
                    os.setxattr(dot,"user.geofront-test",b"original")
                    os.utime(dot,ns=(1700000000000000000,1700000000123456789))
                d=os.open(name,OPEN_DIR,dir_fd=top)
                try:
                    b._same_mount(top,d)
                    marker["targets"][name]={"tree":capture_tree(d),"dot":_dot_original(b._snapshot(d))}
                finally:os.close(d)
            atomic(top,BASELINE,encode(marker),immutable=True)
    return path

def verify_bank(path,phase):
    engine=BetaBackend()
    path=b._canonical_absolute(path)
    if path.parent!=engine.root or not re.fullmatch(PREFIX+r"[a-z0-9_]{8}",path.name):
        raise b.GFSError("Selecciona únicamente el banco nuevo generado por crear.")
    warnings=[]; errors=[]; total_files=0
    with engine._root() as home,engine._target(home,engine.relative(path)) as top:
        marker=json.loads(read_file(top,BASELINE,LIMIT))
        if marker.get("schema")!=1 or marker.get("root")!=str(path) or marker.get("identity")!=b._stable(top) or set(marker.get("targets",{}))!=set(NAMES):
            raise b.GFSError("El manifiesto no corresponde al banco original.")
        for name in NAMES:
            original=marker["targets"][name]
            with engine._target(home,engine.relative(path/name)) as d:
                actual=capture_tree(d,expected=original["tree"])
                for rel,row in actual.items():
                    old=original["tree"][rel]
                    total_files+=row["kind"]=="file"
                    if {k:v for k,v in row.items() if k!="atime_ns"}!={k:v for k,v in old.items() if k!="atime_ns"}:
                        errors.append(f"{name}/{rel}: hash, identidad o metadatos distintos.")
                    if row.get("atime_ns")!=old.get("atime_ns"):
                        warnings.append(f"{name}/{rel}: atime distinto (lecturas externas/Dolphin pueden cambiarlo).")
                now=_dot_original(b._snapshot(d));old=original["dot"]
                if phase=="restaurado":
                    if (now is None)!=(old is None) or (now is not None and
                            {k:v for k,v in now.items() if k!="atime_ns"}!={k:v for k,v in old.items() if k!="atime_ns"}):
                        errors.append(f"{name}: .directory original no restaurada exactamente.")
                    elif now is not None and now["atime_ns"]!=old["atime_ns"]:
                        warnings.append(f"{name}/.directory: atime distinto.")
                else:
                    raw=b._bytes(now)
                    icon=parse(raw).icon
                    expected_dir=engine.data/"icons"
                    if (not icon or Path(icon).parent!=expected_dir or
                            raw != set_icon(b._bytes(old),icon) or
                            old is not None and any(now[k]!=old[k] for k in ("mode","uid","gid","xattrs"))):
                        errors.append(f"{name}: .directory aplicada no conserva el contenido/atributos requeridos.")
    return total_files,errors,warnings

def main():
    initialize()
    parser=argparse.ArgumentParser(description=tr(__doc__))
    sub=parser.add_subparsers(dest="action",required=True)
    sub.add_parser("crear",help=tr("Crear tres carpetas ficticias nuevas y manifest."))
    check=sub.add_parser("verificar",help=tr('Comparar SHA-256 e identidad/metadatos con manifest.'))
    check.add_argument("ruta",type=Path)
    check.add_argument("--fase",choices=("aplicado","restaurado"),required=True)
    args=parser.parse_args()
    try:
        if args.action=="crear":
            path=create_bank()
            print(tr('Banco creado. No se ha aplicado ningún icono.'))
            print(path)
            print(tr('Selecciona exclusivamente estas tres carpetas:'))
            for name in NAMES:print(" -",path/name)
            return 0
        count,errors,warnings=verify_bank(args.ruta,args.fase)
        for msg in warnings:print(tr('AVISO:'),detail(msg))
        for msg in errors:print(tr('ERROR:'),msg)
        if errors:return 2
        print(tr('OK: {0} archivos de contenido conservados (SHA-256, identidad y metadatos), tres carpetas y originales verificados; fase {1}.', count, tr(args.fase)))
        return 0
    except (b.GFSError,OSError,ValueError,KeyError,TypeError) as exc:
        print(tr('DETENIDO:'),detail(exc))
        print(tr('Puede haber quedado un banco ficticio parcial; no se ha aplicado ningún icono.') if args.action=="crear" else tr('No se ha escrito ningún archivo durante la verificación.'))
        return 2

if __name__=="__main__":
    raise SystemExit(main())
