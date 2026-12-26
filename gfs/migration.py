"""Revisión explícita de un journal v1. No modifica ninguna .directory.

V1 nunca almacenó UUID de FS, subvolumen ni generación: comprobar todo lo
disponible y exigir confirmación humana de que se trata del mismo volumen.
No intenta adivinar rutas ni reconciliar operaciones antiguas ambiguas.
"""
import hashlib
import os
from pathlib import Path

from . import backend as b
from .beta import BetaBackend, _empty, _folder
from .desktop_entry import parse
from .icons import ICONS, MAX_STORE_ITEM
from .profile import atomic, encode, read_file, RESOURCE
from .xdg_permissions import validate_directory

def _legacy_equal(now, old, *, folder=False):
    if now is None or old is None:
        return now is old
    if now["identity"][1] != old["identity"][1]:
        return False
    keys = ("mode", "uid", "gid", "mtime_ns", "ctime_ns", "xattrs")
    if not folder:
        keys += ("data", "sha256")
    return all(now[k] == old[k] for k in keys)

def _domain(s):
    return s["fs"], s["fsid"], s["subvol"]

def _asset(engine, root_fd, j, snap, beta):
    icon = parse(b._bytes(snap)).icon
    if not icon:
        raise b.Conflict("Operación aplicada sin icono verificable.")
    if not beta and b.THEME_RX.fullmatch(icon):
        return
    path = Path(icon)
    expected = engine.data / ICONS if beta else engine.root / b.STATE / ICONS
    if path.parent != expected or not RESOURCE.fullmatch(path.name):
        raise b.Conflict("La ruta del recurso gestionado no coincide.")
    if beta:
        with engine._xdg(root_fd, expected) as fd:
            raw = read_file(fd, path.name, MAX_STORE_ITEM)
    else:
        fd = os.open(ICONS, b.DIR_FLAGS, dir_fd=j.fd)
        try:
            st = b._owned_dir(fd, writable=False)
            b._same_mount(j.fd, fd)
            if st.st_mode & 0o077:
                raise b.Conflict("Almacén de iconos no privado.")
            raw = read_file(fd, path.name, MAX_STORE_ITEM)
        finally:
            os.close(fd)
    if hashlib.sha256(raw).hexdigest() != path.name[:64]:
        raise b.Conflict("La huella del recurso aplicado no coincide.")

def _proof(engine, root_fd, j):
    beta = isinstance(engine, BetaBackend)
    entries = {}
    bindings = {}
    report = []
    root = j.data["root_id"]
    for op in j.data["operations"]:
        # Todos los objetos fueron registrados en el mismo montaje por v1.
        if op["folder_id"][0] != root[0] or any(
            op[k] is not None and op[k]["identity"][0] != root[0]
            for k in ("before","after","original")
        ):
            raise b.Conflict(f"{op['relative']}: dispositivos históricos incoherentes.")
        if op["phase"] in ("Pending","Conflict"):
            raise b.Conflict(f"{op['relative']}: operación antigua pendiente o en conflicto ({op['id']}). Revisión manual necesaria; no se migra.")
        entries.setdefault(op["relative"], []).append(op)
    for rel, ops in entries.items():
        try:
            last = ops[-1]
            active = j.active(rel)
            # Original de cada ciclo: debe conservarse sin cambios.
            cycle = None
            for op in ops:
                if op["folder_id"] != last["folder_id"]:
                    raise b.Conflict("Identidades históricas distintas para la misma ruta.")
                if op["phase"] == "Applied":
                    required = cycle["original"] if cycle else op["before"]
                    if required != op["original"]:
                        raise b.Conflict("Cadena de originales incoherente.")
                    cycle = op
                elif op["phase"] == "Restored":
                    if cycle is None or op["original"] != cycle["original"]:
                        raise b.Conflict("Restauración sin original verificable.")
                    cycle = None
            key = "before" if last["phase"] == "Aborted" else "after"
            with engine._target(root_fd, rel) as fd:
                engine._verify_location(root_fd, rel, fd)
                folder = _folder(fd)
                if folder["identity"][1] != last["folder_id"][1]:
                    raise b.Conflict("Inodo de carpeta distinto.")
                if _domain(folder["stable_id"]) != _domain(j.root_stable):
                    raise b.Conflict("Carpeta en distinto volumen/subvolumen.")
                if beta:
                    _empty(fd)
                    if last["folder_after"] is None or not _legacy_equal(folder,last["folder_after"],folder=True):
                        raise b.Conflict("Metadatos de carpeta distintos o incompletos.")
                else:
                    # No existían metadatos de carpeta en v1 laboratorio.
                    if any(b.TEMP_RX.fullmatch(n) for n in os.listdir(fd)):
                        raise b.Conflict("Hay temporales no reconciliados.")
                now = b._snapshot(fd)
                if not _legacy_equal(now,last[key]):
                    raise b.Conflict(".directory no coincide exactamente con los metadatos registrados.")
                if now is not None and _domain(now["stable_id"]) != _domain(j.root_stable):
                    raise b.Conflict(".directory en distinto volumen/subvolumen.")
                if active:
                    if not _legacy_equal(now,active["after"]):
                        raise b.Conflict("El último icono activo no coincide.")
                    _asset(engine,root_fd,j,now,beta)
                    bound_op, bound_key = active, "after"
                else:
                    bound_op, bound_key = last, key
                # El vínculo solo prueba el objeto actual, nunca los inodos
                # históricos de .directory que ya no existen.
                bindings[rel] = {"folder":folder["stable_id"],"op":bound_op["id"],
                                 "key":bound_key,"snapshot":now["stable_id"] if now else None}
                report.append({"ruta":str(engine.root/rel),"operaciones":len(ops),
                               "activo":bool(active),"inodo":folder["identity"][1],
                               "icono_actual":parse(b._bytes(now)).icon,
                               "icono_original":parse(b._bytes(active["original"])).icon if active else None,
                               "prueba": {"folder":{k:v for k,v in folder.items() if k!="atime_ns"},
                                          "dot":{k:v for k,v in now.items() if k!="atime_ns"} if now else None}})
        except (b.GFSError,OSError,ValueError) as exc:
            raise b.Conflict(f"{rel}: {exc} No se migra; se conservan journal y respaldos.") from exc
    return bindings, report

def migrate(engine, confirmation=None):
    """Devuelve informe/token; solo confirmación exacta permite migrar."""
    with engine._root() as root_fd, engine._journal(root_fd,create=False,legacy=True) as j:
        if j is None or not hasattr(j,"raw"):
            return {"status":"Sin journal anterior","folders":[]}
        if j.data["schema"] == 2:
            return {"status":"Ya migrado; no se ha cambiado nada","folders":[]}
        raw = read_file(j.fd,b.JOURNAL,b.MAX_JOURNAL)
        if raw != j.raw:
            raise b.Conflict("El journal cambió durante la apertura.")
        bindings, report = _proof(engine,root_fd,j)
        oldhash = hashlib.sha256(raw).hexdigest()
        archive = "legacy-"+oldhash+".json"
        proof = {"legacy_sha256":oldhash,"root":j.root_stable,"current_device":j.identity,
                 "bindings":bindings,"report":report}
        token = hashlib.sha256(encode(proof)).hexdigest()
        result = {"status":"Revisión necesaria","old_root":j.data["root_id"],"current_root":j.identity,
                  "stable_root":j.root_stable,"folders":report,"token":token,"archive":archive}
        if confirmation is None:
            return result
        if confirmation != token:
            raise b.Conflict("La confirmación no coincide con esta revisión. Repetir el informe; no se ha escrito nada.")
        # Repetir prueba en el mismo bloqueo, incluida la huella exacta del journal.
        check_bindings, check_report = _proof(engine,root_fd,j)
        if check_bindings != bindings or check_report != report or read_file(j.fd,b.JOURNAL,b.MAX_JOURNAL)!=raw:
            raise b.Conflict("La evidencia cambió después de la revisión.")
        if isinstance(engine,BetaBackend):
            j.verify_current()
            j._verify_backups()
        else:
            j.verify_location()
        # Exactos los bytes anteriores, sin modificar ninguna copia por operación.
        atomic(j.fd,archive,raw,immutable=True)
        if read_file(j.fd,archive,b.MAX_JOURNAL)!=raw or read_file(j.fd,b.JOURNAL,b.MAX_JOURNAL)!=raw:
            raise b.Conflict("No se pudo verificar la copia previa a migración.")
        j.data.update(schema=2,root_stable=j.root_stable,legacy_bindings=bindings,
                      legacy_archive=archive)
        j._validate()
        j.save()
        result["status"]="Migrado. Ninguna .directory modificada"
        return result
