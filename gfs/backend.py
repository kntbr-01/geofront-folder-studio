"""Adaptador Linux/KDE de laboratorio, independiente de cualquier interfaz.

Operaciones por descriptor y sin seguir enlaces. El journal conserva el primer
estado y toda operación posterior. La API puede portarse a C# sin depender del CLI.
"""
from __future__ import annotations

import base64
import contextlib
import errno
import fcntl
import hashlib
import json
import os
import re
import stat
import time
import uuid
from pathlib import Path
from typing import Any, Iterator

from .desktop_entry import MAX_DIRECTORY, FormatError, parse, set_icon
from .icons import IconAsset, ICONS, PREVIEWS, import_file, normalize, put, preview_html

STATE = ".gfs-lab-state"
JOURNAL = "journal.json"
DOT = ".directory"
MAX_JOURNAL = 64 * 1024 * 1024
# Un límite deliberado para el laboratorio, no una operación recursiva.
MAX_OPERATIONS = 256
DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW
READ_FLAGS = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_NOATIME
TEMP_RX = re.compile(r"\.gfs-[0-9a-f]{32}\.tmp\Z")
THEME_RX = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")
Snapshot = dict[str, Any] | None


class GFSError(Exception):
    """Error que no implica cambio de icono confirmado."""


class Conflict(GFSError):
    """El estado cambió; no se debe sobrescribir."""


class Pending(GFSError):
    """Resultado no determinado; se mantiene journal para recuperar."""


def _b64(b: bytes) -> str:
    return base64.b64encode(b).decode("ascii")


def _unb64(s: str) -> bytes:
    return base64.b64decode(s, validate=True)


def _identity(st: os.stat_result) -> list[int]:
    return [st.st_dev, st.st_ino]


def _stable(fd):
    from .identity import stable
    return stable(fd)


def _valid_stable(value):
    from .identity import valid
    return valid(value)


def _write_all(fd: int, data: bytes) -> None:
    view = memoryview(data)
    while view:
        count = os.write(fd, view)
        if count <= 0:
            raise OSError(errno.EIO, "Escritura incompleta")
        view = view[count:]


def _read_all(fd: int, limit: int) -> bytes:
    chunks = []
    remaining = limit + 1
    while remaining > 0:
        chunk = os.read(fd, min(remaining, 65536))
        if not chunk:
            break
        chunks.append(chunk)
        remaining -= len(chunk)
    data = b"".join(chunks)
    if len(data) > limit:
        raise GFSError("Archivo supera el tamaño permitido.")
    return data


def _canonical_absolute(value: str | Path) -> Path:
    raw = os.fspath(value)
    p = Path(raw).expanduser()
    if not p.is_absolute() or ".." in p.parts or "\x00" in raw:
        raise GFSError("Se requiere una ruta absoluta sin '..'.")
    return p


def _open_dir_path(p: Path) -> int:
    """Abrir desde / sin que ningún componente pueda ser un symlink."""
    fd = os.open("/", DIR_FLAGS)
    try:
        for component in p.parts[1:]:
            nxt = os.open(component, DIR_FLAGS, dir_fd=fd)
            os.close(fd)
            fd = nxt
        return fd
    except BaseException:
        os.close(fd)
        raise


def _mount_id(fd: int) -> int:
    """Linux mount ID: distingue submontajes/bind mounts del mismo dispositivo."""
    try:
        with open(f"/proc/self/fdinfo/{fd}", encoding="ascii") as info:
            for line in info:
                if line.startswith("mnt_id:"):
                    return int(line.split(":",1)[1])
    except (OSError, ValueError) as exc:
        raise GFSError("No se pudo verificar el montaje Linux.") from exc
    raise GFSError("Identidad de montaje no disponible; no escribir.")

def _same_mount(first: int, second: int) -> None:
    if (os.fstat(first).st_dev != os.fstat(second).st_dev
            or _mount_id(first) != _mount_id(second)):
        raise GFSError("No se admiten submontajes, incluidos bind mounts, dentro del laboratorio.")


def _owned_dir(fd: int, *, writable: bool = True) -> os.stat_result:
    st = os.fstat(fd)
    if st.st_uid != os.geteuid():
        raise GFSError("La carpeta no pertenece al usuario.")
    if writable and (not (st.st_mode & stat.S_IWUSR and st.st_mode & stat.S_IXUSR)
                     or not os.access(".", os.W_OK | os.X_OK, dir_fd=fd, effective_ids=True)):
        raise GFSError("Carpeta sin permiso de escritura o acceso.")
    return st


def _metadata(fd: int, *, proven_gids=None) -> dict[str, Any]:
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
        raise GFSError("Se rechazan archivos especiales o con enlaces duros.")
    if st.st_uid != os.geteuid():
        raise GFSError("El archivo no pertenece al usuario.")
    if st.st_mode & (stat.S_ISUID | stat.S_ISGID | stat.S_ISVTX):
        raise GFSError("Permisos especiales no admitidos.")
    if not st.st_mode & stat.S_IWUSR:
        raise GFSError("El archivo no tiene permiso de escritura para su propietario.")
    from .xdg_permissions import validate_regular
    st = validate_regular(fd, ".directory", proven_gids=proven_gids, scope="de metadatos de carpeta")
    attrs = {name: _b64(os.getxattr(fd, name)) for name in sorted(os.listxattr(fd))}
    return {
        "identity": _identity(st), "stable_id": _stable(fd), "mode": stat.S_IMODE(st.st_mode),
        "uid": st.st_uid, "gid": st.st_gid, "mtime_ns": st.st_mtime_ns,
        "atime_ns": st.st_atime_ns, "ctime_ns": st.st_ctime_ns, "xattrs": attrs,
    }


def _snapshot(fd: int, name: str = DOT) -> Snapshot:
    # O_NONBLOCK evita bloquear accidentalmente una FIFO; O_NOFOLLOW rechaza enlaces.
    try:
        # lstat evita abrir dispositivos / FIFO / directorios intencionadamente.
        initial = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(initial.st_mode) or initial.st_nlink != 1:
        raise GFSError("Metadatos no ordinarios: enlace, directorio o archivo especial.")
    src = os.open(name, READ_FLAGS, dir_fd=fd)
    try:
        _same_mount(fd, src)
        proof = set()
        meta = _metadata(src, proven_gids=proof)
        if meta["identity"] != _identity(initial):
            raise Conflict("El archivo cambió durante la apertura.")
        data = _read_all(src, MAX_DIRECTORY)
        later = _metadata(src, proven_gids=proof)
        if meta != later:
            raise Conflict("El archivo cambió durante la lectura.")
        final = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if _identity(final) != meta["identity"] or final.st_ctime_ns != meta["ctime_ns"]:
            raise Conflict("El archivo cambió durante la lectura.")
        return {**meta, "data": _b64(data), "sha256": hashlib.sha256(data).hexdigest()}
    finally:
        os.close(src)


def _bytes(snap: Snapshot) -> bytes | None:
    return None if snap is None else _unb64(snap["data"])


def _matches(a: Snapshot, b: Snapshot, *, strict: bool = False) -> bool:
    """La identidad, contenido, permisos, xattrs y mtime deben coincidir.

    ctime cambia al renombrar temporal -> .directory, por eso no se compara
    durante recuperación; tampoco atime, que una lectura ajena puede cambiar.
    """
    if a is None or b is None:
        return a is b
    keys = ("identity", "mode", "uid", "gid", "mtime_ns", "xattrs", "data", "sha256")
    if strict:
        keys += ("ctime_ns",)
    return all(a[k] == b[k] for k in keys) and a.get("stable_id") == b.get("stable_id")


def _persistent_matches(a: Snapshot, b: Snapshot, *, strict: bool = False) -> bool:
    if a is None or b is None:
        return a is b
    if not _valid_stable(a.get("stable_id")) or a.get("stable_id") != b.get("stable_id"):
        return False
    return _matches(a, {**b, "identity": a["identity"]}, strict=strict)


def _remove_persisted_temp(fd, name, expected):
    if name and expected is not None:
        actual = _snapshot(fd, name)
        if _persistent_matches(actual, expected):
            _remove_own_temp(fd, name, actual)



def _stage(fd: int, name: str, data: bytes, metadata: Snapshot,
           *, restore_times: bool) -> dict[str, Any]:
    """Crear exclusivamente un temporal propio; comprobar preservación antes de usarlo."""
    if not TEMP_RX.fullmatch(name):
        raise GFSError("Nombre de temporal inválido.")
    if metadata is not None:
        from .xdg_permissions import validate_preserved_metadata
        validate_preserved_metadata(metadata, name)
    tmp = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_CLOEXEC | os.O_NOFOLLOW,
                  0o600, dir_fd=fd)
    try:
        _write_all(tmp, data)
        if metadata is not None:
            current = os.fstat(tmp)
            if current.st_uid != metadata["uid"]:
                raise GFSError("No se puede conservar el propietario.")
            if current.st_gid != metadata["gid"]:
                os.fchown(tmp, -1, metadata["gid"])
            os.fchmod(tmp, metadata["mode"])
            # ACL POSIX suele estar en system.posix_acl_access. No suprimir
            # datos heredados inadvertidamente en un archivo nuevo sin original.
            for attr in os.listxattr(tmp):
                if attr not in metadata["xattrs"]:
                    os.removexattr(tmp, attr)
            for attr, value in metadata["xattrs"].items():
                os.setxattr(tmp, attr, _unb64(value))
            if restore_times:
                os.utime(tmp, ns=(metadata["atime_ns"], metadata["mtime_ns"]))
            actual = _metadata(tmp)
            for key in ("mode", "uid", "gid", "xattrs"):
                if actual[key] != metadata[key]:
                    raise GFSError("No se pueden conservar permisos, propietario, grupo o xattrs.")
            if restore_times and (actual["mtime_ns"] != metadata["mtime_ns"]
                                  or actual["atime_ns"] != metadata["atime_ns"]):
                raise GFSError("No se pueden recuperar las marcas temporales.")
        os.fsync(tmp)
    except BaseException:
        # Conservar una entrada desplazada por otro proceso. El descriptor
        # abierto no puede confundirse con un archivo distinto por nombre.
        try:
            actual = os.fstat(tmp)
            named = os.stat(name, dir_fd=fd, follow_symlinks=False)
            if (stat.S_ISREG(named.st_mode) and named.st_nlink == actual.st_nlink == 1
                    and _identity(named) == _identity(actual)
                    and named.st_ctime_ns == actual.st_ctime_ns):
                os.unlink(name, dir_fd=fd)
        except OSError:
            pass
        finally:
            os.close(tmp)
        raise
    else:
        os.close(tmp)
    snap = _snapshot(fd, name)
    if snap is None or _bytes(snap) != data:
        raise Conflict("Temporal alterado antes de aplicar.")
    return snap


def _remove_own_temp(fd: int, name: str | None, expected: Snapshot) -> None:
    if name is None or not TEMP_RX.fullmatch(name) or expected is None:
        return
    if _matches(_snapshot(fd, name), expected, strict=True):
        named = os.stat(name, dir_fd=fd, follow_symlinks=False)
        if (stat.S_ISREG(named.st_mode) and named.st_nlink == 1
                and _identity(named) == expected["identity"]
                and named.st_ctime_ns == expected["ctime_ns"]):
            os.unlink(name, dir_fd=fd)
            os.fsync(fd)




class LabBackend:
    """Motor experimental. El único destino aceptado es GFS-PRUEBA o sus hijas."""

    def __init__(self, lab_root: str | Path):
        if os.geteuid() == 0:
            raise GFSError("No ejecutar con sudo/root.")
        self.root = _canonical_absolute(lab_root)
        if self.root.name != "GFS-PRUEBA":
            raise GFSError("La raíz debe llamarse exactamente GFS-PRUEBA.")
        home = _canonical_absolute(Path.home())
        if not (self.root.is_relative_to(home) or self.root.is_relative_to(Path("/tmp"))):
            raise GFSError("El laboratorio debe estar dentro de tu home o /tmp.")

    @contextlib.contextmanager
    def _root(self, *, writable: bool = True) -> Iterator[int]:
        from .xdg import from_home
        from .xdg_permissions import validate_directory
        home = _canonical_absolute(Path.home())
        if self.root.is_relative_to(home):
            anchor = _open_dir_path(home)
            try:
                with from_home(anchor, home, self.root, scope="del laboratorio") as fd:
                    _owned_dir(fd, writable=writable)
                    yield fd
            finally:
                os.close(anchor)
        else:
            # /tmp explícito sigue siendo posible, bajo un ancla sticky de root
            # y con la misma validación de cada componente propiedad del usuario.
            anchor = _open_dir_path(Path("/tmp"))
            fd = os.dup(anchor)
            try:
                st = os.fstat(anchor)
                if st.st_uid == os.geteuid():
                    validate_directory(anchor, "/tmp", scope="del laboratorio")
                elif st.st_uid != 0 or (st.st_mode & 0o022 and not st.st_mode & stat.S_ISVTX):
                    raise GFSError("Ancla /tmp insegura.")
                current = Path("/tmp")
                proof = set()
                for part in self.root.relative_to(current).parts:
                    current = current / part
                    nxt = os.open(part, DIR_FLAGS, dir_fd=fd)
                    os.close(fd); fd = nxt
                    _same_mount(anchor, fd)
                    validate_directory(fd, current, scope="del laboratorio", proven_gids=proof)
                _owned_dir(fd, writable=writable)
                yield fd
            finally:
                os.close(fd); os.close(anchor)

    def relative(self, target: str | Path | None) -> str:
        if target is None:
            return "."
        p = Path(target).expanduser()
        if ".." in p.parts:
            raise GFSError("No se permite '..'.")
        if not p.is_absolute():
            p = self.root / p
        if not p.is_relative_to(self.root):
            raise GFSError("Destino fuera del laboratorio.")
        rel = p.relative_to(self.root)
        if STATE in rel.parts or any(x.startswith(".gfs-") for x in rel.parts):
            raise GFSError("Destino reservado al motor.")
        return str(rel)

    @contextlib.contextmanager
    def _target(self, root_fd: int, rel: str, *, writable: bool = True) -> Iterator[int]:
        # Validar también relativos procedentes del journal.
        if self.relative(rel) != rel:
            raise GFSError("Ruta del journal no válida.")
        from .xdg import from_home
        with from_home(root_fd, self.root, self.root / rel, scope="destino de laboratorio") as fd:
            _owned_dir(fd, writable=writable)
            yield fd

    def _verify_location(self, root_fd: int, rel: str, target_fd: int) -> None:
        # Reabrir por ruta y cotejar identidades justo antes de modificar.
        with self._root() as fresh_root:
            if _identity(os.fstat(fresh_root)) != _identity(os.fstat(root_fd)):
                raise Conflict("La raíz de laboratorio se ha desplazado o sustituido.")
            with self._target(fresh_root, rel) as fresh_target:
                if _identity(os.fstat(fresh_target)) != _identity(os.fstat(target_fd)):
                    raise Conflict("La carpeta destino ha cambiado de identidad.")

    @contextlib.contextmanager
    def _journal(self, root_fd: int, *, create: bool, legacy=False) -> Iterator[Journal | None]:
        if create:
            try:
                os.mkdir(STATE, 0o700, dir_fd=root_fd)
                os.fsync(root_fd)
            except FileExistsError:
                pass
        try:
            fd = os.open(STATE, DIR_FLAGS, dir_fd=root_fd)
        except FileNotFoundError:
            if create:
                raise
            yield None
            return
        lock = None
        try:
            st = _owned_dir(fd)
            _same_mount(root_fd, fd)
            if stat.S_IMODE(st.st_mode) & 0o077:
                raise GFSError("El directorio del journal no es privado (se requiere 0700).")
            from .xdg_permissions import validate_directory, validate_regular
            validate_directory(fd, self.root / STATE, private=True, scope="del journal")
            lock = os.open("lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW | os.O_NONBLOCK,
                           0o600, dir_fd=fd)
            st = os.fstat(lock)
            if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != os.geteuid()
                    or stat.S_IMODE(st.st_mode) & 0o077):
                raise GFSError("Bloqueo del journal inseguro.")
            validate_regular(lock, self.root / STATE / "lock", private=True, scope="del journal")
            _same_mount(fd, lock)
            fcntl.flock(lock, fcntl.LOCK_EX)
            def verify():
                validate_directory(fd, self.root / STATE, private=True, scope="del journal")
                validate_regular(lock, self.root / STATE / "lock", private=True, scope="del journal")
                with self._root() as fresh:
                    if _identity(os.fstat(fresh)) != _identity(os.fstat(root_fd)):
                        raise Conflict("Raíz del laboratorio desplazada.")
                state = os.stat(STATE, dir_fd=root_fd, follow_symlinks=False)
                current_lock = os.stat("lock", dir_fd=fd, follow_symlinks=False)
                if (not stat.S_ISDIR(state.st_mode) or _identity(state) != _identity(os.fstat(fd))
                        or not stat.S_ISREG(current_lock.st_mode) or _identity(current_lock) != _identity(os.fstat(lock))):
                    raise Conflict("Journal o bloqueo del laboratorio desplazado.")
            journal = Journal(fd, self.root, _identity(os.fstat(root_fd)), _stable(root_fd), legacy=legacy, verify=verify)
            yield journal
        finally:
            if lock is not None:
                os.close(lock)
            os.close(fd)

    def _resolve_icon(self, icon: str | IconAsset) -> tuple[str, IconAsset | None]:
        if isinstance(icon, str) and THEME_RX.fullmatch(icon):
            return icon, None
        if isinstance(icon, IconAsset):
            # A public API caller cannot bypass normalization by constructing an asset.
            asset = normalize(icon.data, icon.extension)
        else:
            asset = import_file(icon)
        val = str(self.root / STATE / ICONS / asset.filename)
        if val != val.strip() or any(c in val for c in "\r\n\x00\\$"):
            raise GFSError("Ruta del almacén no admitida por KConfig.")
        return val, asset

    def store_icon(self, icon: str | IconAsset, *, confirm: bool = False) -> dict[str, Any]:
        val, asset = self._resolve_icon(icon)
        if asset is None:
            raise GFSError("No se almacena un nombre del tema; indica archivo o diseño.")
        result = {**asset.info(), "path": val,
                  "status": "Validado; no guardado" if not confirm else "Guardado"}
        with self._root(writable=confirm) as root_fd:
            if confirm:
                with self._journal(root_fd, create=True) as journal:
                    assert journal is not None
                    self._verify_location(root_fd, ".", root_fd)
                    name = put(journal.fd, ICONS, asset.data, asset.extension)
                    if name != asset.filename:
                        raise Conflict("Nombre de recurso inesperado.")
        return result

    def preview(self, icon: str | IconAsset, *, confirm: bool = False,
                label: str = "Icono seleccionado") -> dict[str, Any]:
        _, asset = self._resolve_icon(icon)
        if asset is None:
            raise GFSError("No se renderizan iconos de tema en este hito.")
        result = {**asset.info(), "status": "Validado; no se ha escrito vista previa"}
        with self._root(writable=confirm) as root_fd:
            if confirm:
                page = preview_html(asset, label)
                with self._journal(root_fd, create=True) as journal:
                    assert journal is not None
                    self._verify_location(root_fd, ".", root_fd)
                    name = put(journal.fd, PREVIEWS, page, "html")
                result["path"] = str(self.root / STATE / PREVIEWS / name)
                result["status"] = "Vista previa guardada; no aplicada"
        return result

    def inspect(self, target: str | Path | None = None, icon: str | IconAsset | None = None) -> dict[str, Any]:
        """Inspección y borrador sin crear journal ni escribir en ninguna carpeta."""
        rel = self.relative(target)
        val = None if icon is None else self._resolve_icon(icon)[0]
        with self._root(writable=False) as root_fd, self._target(root_fd, rel, writable=False) as fd:
            snap = _snapshot(fd)
            parsed = parse(_bytes(snap))
            proposed = None if val is None else set_icon(_bytes(snap), val)
            return {"folder": str(self.root / rel), "relative": rel,
                    "identity": _identity(os.fstat(fd)), "exists": snap is not None,
                    "icon": parsed.icon, "proposed": val,
                    "would_change": proposed is not None and proposed != _bytes(snap),
                    "revision": _revision(snap, _identity(os.fstat(fd)), _stable(fd))}

    def apply(self, target: str | Path | None, icon: str | IconAsset, *,
              expected_revision: str | None = None, expected_icon: str | None = None,
              batch: str | None = None) -> dict[str, Any]:
        """Aplicar a una carpeta tras confirmar. Conserva el primer original."""
        rel = self.relative(target)
        val, asset = self._resolve_icon(icon)
        if expected_icon is not None and val != expected_icon:
            raise Conflict("El icono fuente cambió desde la inspección.")
        with self._root() as root_fd, self._target(root_fd, rel) as fd:
            before = _snapshot(fd)
            data = set_icon(_bytes(before), val)
            if expected_revision is not None and expected_revision != _revision(before, _identity(os.fstat(fd)), _stable(fd)):
                raise Conflict("El destino cambió desde la inspección.")
            with self._journal(root_fd, create=(_bytes(before) != data or asset is not None)) as journal:
                if journal is None:
                    return {"status": "Sin cambios", "folder": str(self.root / rel)}
                journal.guard(rel, _stable(fd))
                active = journal.active(rel)
                if active and (not _persistent_matches(before, journal.bound_snapshot(active, "after"), strict=True)):
                    raise Conflict("La carpeta o su .directory cambió desde GEOFRONT.")
                if not _matches(before, _snapshot(fd), strict=True):
                    raise Conflict("El destino cambió antes de preparar la escritura.")
                if asset is not None:
                    self._verify_location(root_fd, rel, fd)
                    name = put(journal.fd, ICONS, asset.data, asset.extension)
                    if name != asset.filename:
                        raise Conflict("Nombre de recurso inesperado.")
                if _bytes(before) == data:
                    return {"status": "Sin cambios", "folder": str(self.root / rel)}
                original = active["original"] if active else before
                return self._commit(root_fd, fd, journal, rel, "apply", before, original,
                                    data, before, batch=batch)

    def restore(self, target: str | Path | None, *, batch: str | None = None, expected_revision: str | None = None) -> dict[str, Any]:
        """Volver al primer estado anterior a GEOFRONT, no al icono genérico por defecto."""
        rel = self.relative(target)
        with self._root() as root_fd, self._target(root_fd, rel) as fd:
            with self._journal(root_fd, create=False) as journal:
                if journal is None:
                    return {"status": "Sin historial", "folder": str(self.root / rel)}
                journal.guard(rel, _stable(fd))
                active = journal.active(rel)
                if active is None:
                    return {"status": "Sin historial", "folder": str(self.root / rel)}
                before = _snapshot(fd)
                if expected_revision is not None and _revision(before, _identity(os.fstat(fd)), _stable(fd)) != expected_revision:
                    raise Conflict("Destino cambió desde la inspección.")
                if not _persistent_matches(before, journal.bound_snapshot(active, "after"), strict=True):
                    raise Conflict("Cambio externo: se conserva el estado actual. No se restaura.")
                original = active["original"]
                return self._commit(root_fd, fd, journal, rel, "restore", before, original,
                                    _bytes(original), original, batch=batch)

    def _commit(self, root_fd: int, fd: int, journal: Journal, rel: str, kind: str,
                before: Snapshot, original: Snapshot, data: bytes | None,
                metadata: Snapshot, *, batch: str | None) -> dict[str, Any]:
        if len(journal.data["operations"]) >= MAX_OPERATIONS:
            raise GFSError("Journal de laboratorio lleno; no se descarta historial automáticamente.")
        operation_id = uuid.uuid4().hex
        name = f".gfs-{operation_id}.tmp" if data is not None else None
        after = None
        # Fase de staging: no se toca .directory.
        if name is not None:
            after = _stage(fd, name, data, metadata, restore_times=(kind == "restore"))
            try:
                os.fsync(fd)
            except OSError:
                with contextlib.suppress(OSError, GFSError):
                    _remove_own_temp(fd, name, after)
                raise
        op = {"id": operation_id, "batch": batch or operation_id, "relative": rel,
              "folder_id": _identity(os.fstat(fd)), "folder_stable": _stable(fd), "kind": kind, "phase": "Pending",
              "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
              "before": before, "after": after, "original": original, "temp": name}
        journal.data["operations"].append(op)
        # Si el guardado falla, puede haber llegado a disco. No tocar destino;
        # mantener el temporal para una recuperación conservadora.
        try:
            journal.save()
        except Exception as exc:
            raise Pending("No se pudo confirmar el journal previo. .directory no modificado; revisar journal.") from exc
        try:
            self._verify_location(root_fd, rel, fd)
            if not _matches(before, _snapshot(fd), strict=True):
                raise Conflict("Cambios entre la planificación y la escritura.")
            if name is not None and not _matches(after, _snapshot(fd, name), strict=True):
                raise Conflict("El temporal cambió antes de escribir.")
            if data is None:
                os.unlink(DOT, dir_fd=fd)
            elif before is None:
                # Creación sin sobrescribir: link falla si apareció .directory.
                os.link(name, DOT, src_dir_fd=fd, dst_dir_fd=fd, follow_symlinks=False)
                os.unlink(name, dir_fd=fd)
            else:
                os.replace(name, DOT, src_dir_fd=fd, dst_dir_fd=fd)
            os.fsync(fd)
            final = _snapshot(fd)
            if not _matches(final, after):
                raise Conflict("La verificación posterior no coincide.")
            op["after"] = final
            op["phase"] = "Restored" if kind == "restore" else "Applied"
            journal.save()
        except Exception as exc:
            # Si no ha cambiado, marcar abortado; si hay duda, conservar Pending.
            op["phase"] = "Pending"
            try:
                now = _snapshot(fd)
                if _matches(now, before, strict=True):
                    _remove_own_temp(fd, name, after)
                    op["phase"] = "Aborted"
                    journal.save()
                    raise GFSError(f"Operación abortada sin cambiar .directory: {exc}") from exc
            except GFSError:
                if op["phase"] == "Aborted":
                    raise
            except Exception:
                pass
            raise Pending(f"Operación pendiente ({operation_id[:8]}): {exc}. Ejecuta recover.") from exc
        return {"status": "Restaurado" if kind == "restore" else "Aplicado",
                "folder": str(self.root / rel), "operation": operation_id}

    def history(self) -> list[dict[str, Any]]:
        with self._root() as root_fd, self._journal(root_fd, create=False) as journal:
            if journal is None:
                return []
            result = []
            for op in journal.data["operations"]:
                result.append({k: op[k] for k in ("id", "relative", "kind", "phase", "time", "batch")})
            return result

    def recover(self) -> list[dict[str, Any]]:
        """Reconciliar estados tras una interrupción; nunca reescribir .directory."""
        result = []
        with self._root() as root_fd, self._journal(root_fd, create=False) as journal:
            if journal is None:
                return []
            for op in journal.data["operations"]:
                if op["phase"] not in ("Pending", "Conflict"):
                    continue
                try:
                    with self._target(root_fd, op["relative"]) as fd:
                        self._verify_location(root_fd, op["relative"], fd)
                        if journal.folder_stable(op) != _stable(fd):
                            raise Conflict("Identidad de destino distinta.")
                        # Si se interrumpió la creación entre link y unlink,
                        # ambos enlaces apuntan al temporal propio. Validar
                        # identidad antes de quitar exclusivamente el temporal.
                        self._recover_link(fd, op)
                        now = _snapshot(fd)
                        if _persistent_matches(now, op["after"]):
                            _remove_persisted_temp(fd, op["temp"], op["after"])
                            os.fsync(fd)
                            op["after"] = now
                            op["phase"] = "Restored" if op["kind"] == "restore" else "Applied"
                        elif _persistent_matches(now, op["before"], strict=True):
                            _remove_persisted_temp(fd, op["temp"], op["after"])
                            op["phase"] = "Aborted"
                        else:
                            raise Conflict("Estado distinto del original y del previsto.")
                except (OSError, GFSError) as exc:
                    op["phase"] = "Conflict"
                    result.append({"folder": op["relative"], "status": "Conflict", "error": str(exc)})
                else:
                    result.append({"folder": op["relative"], "status": op["phase"]})
                journal.save()
        return result

    @staticmethod
    def _recover_link(fd: int, op: dict[str, Any]) -> None:
        name, after = op["temp"], op["after"]
        if op["before"] is not None or not name or after is None:
            return
        if not TEMP_RX.fullmatch(name):
            raise GFSError("Nombre de temporal en journal no válido.")
        try:
            dest = os.stat(DOT, dir_fd=fd, follow_symlinks=False)
            temp = os.stat(name, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            return
        if (stat.S_ISREG(dest.st_mode) and stat.S_ISREG(temp.st_mode)
                and dest.st_nlink == temp.st_nlink == 2
                and _identity(dest) == _identity(temp)
                and dest.st_uid == os.geteuid()):
            src = os.open(name, READ_FLAGS, dir_fd=fd)
            try:
                _same_mount(fd, src)
                if _identity(os.fstat(src)) != _identity(temp) or _stable(src) != after.get("stable_id"):
                    raise Conflict("El enlace temporal no pertenece a la operación.")
                data = _read_all(src, MAX_DIRECTORY)
                if data != _bytes(after) or stat.S_IMODE(dest.st_mode) != after["mode"] or dest.st_mtime_ns != after["mtime_ns"] or dest.st_gid != after["gid"] or {key:_b64(os.getxattr(src,key)) for key in os.listxattr(src)} != after["xattrs"]:
                    raise Conflict("El enlace temporal cambió.")
                if _identity(os.stat(name,dir_fd=fd,follow_symlinks=False)) != _identity(temp) or _identity(os.stat(DOT,dir_fd=fd,follow_symlinks=False)) != _identity(dest):
                    raise Conflict("El enlace temporal cambió.")
            finally:
                os.close(src)
            # No se elimina .directory. Solo se quita el propio enlace temporal
            # cuyo inodo había sido registrado antes de la operación.
            os.unlink(name, dir_fd=fd)
            os.fsync(fd)


def _revision(s: Snapshot, folder_id: list[int], folder_stable=None) -> str:
    current = None if s is None else {k: v for k, v in s.items() if k != "atime_ns"}
    return hashlib.sha256(json.dumps({"folder_id": folder_id, "folder_stable": folder_stable, "metadata": current},
                                     sort_keys=True).encode()).hexdigest()


def _valid_identity(value: Any) -> bool:
    return isinstance(value, list) and len(value) == 2 and all(type(n) is int and n >= 0 for n in value)


class Journal:
    """Journal JSON privado, sustitución atómica y fsync de archivo y directorio."""

    def __init__(self, fd: int, root: Path, identity: list[int], root_stable, *, legacy=False, verify=None):
        self.fd = fd
        self.root = str(root)
        self.identity = identity
        self.root_stable = root_stable
        self.allow_legacy = legacy
        self.verify_location = verify
        try:
            st = os.stat(JOURNAL, dir_fd=fd, follow_symlinks=False)
        except FileNotFoundError:
            self.data = {"schema": 2, "root": self.root, "root_id": identity, "root_stable": root_stable, "operations": []}
            return
        if (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1 or st.st_uid != os.geteuid()
                or stat.S_IMODE(st.st_mode) & 0o077):
            raise GFSError("Journal inseguro.")
        r = os.open(JOURNAL, READ_FLAGS, dir_fd=fd)
        try:
            if _identity(os.fstat(r)) != _identity(st):
                raise Conflict("El journal cambió al abrir.")
            from .xdg_permissions import validate_regular
            validate_regular(r, JOURNAL, private=True, scope="del journal")
            _same_mount(fd, r)
            self.raw = _read_all(r, MAX_JOURNAL)
            self.data = json.loads(self.raw)
        except (ValueError, UnicodeError) as exc:
            raise GFSError("Journal ilegible; no sobrescribir.") from exc
        finally:
            os.close(r)
        self._validate()

    def _validate(self) -> None:
        d = self.data
        if (not isinstance(d, dict) or d.get("root") != self.root
                or not _valid_identity(d.get("root_id")) or not isinstance(d.get("operations"), list)):
            raise GFSError("Journal incompatible o pertenece a otro laboratorio.")
        if d.get("schema") == 1:
            if not self.allow_legacy:
                raise GFSError("Journal de Beta/Alpha anterior: requiere revisión explícita con python3 -B recuperar_identidad.py. No se modifica nada.")
            if d["root_id"][1] != self.identity[1]:
                raise Conflict("El inodo de la raíz histórica es distinto.")
        elif d.get("schema") != 2 or not _valid_stable(d.get("root_stable")) or d["root_stable"] != self.root_stable:
            raise GFSError("Journal incompatible o identidad persistente de la raíz distinta.")
        bindings = d.get("legacy_bindings", {})
        if not isinstance(bindings, dict):
            raise GFSError("Vínculos históricos inválidos.")
        for rel, binding in bindings.items():
            if (not isinstance(binding, dict) or not _valid_stable(binding.get("folder")) or
                    not isinstance(binding.get("op"), str) or
                    binding.get("snapshot") is not None and not _valid_stable(binding["snapshot"])):
                raise GFSError("Vínculo histórico inválido.")
        if d["schema"] == 2 and ("legacy_archive" in d or bindings):
            from .profile import read_file
            archive = d.get("legacy_archive", "")
            if not isinstance(archive, str) or not re.fullmatch(r"legacy-[a-f0-9]{64}\.json", archive):
                raise GFSError("Copia histórica no identificable.")
            raw = read_file(self.fd, archive, MAX_JOURNAL)
            if hashlib.sha256(raw).hexdigest() != archive[7:-5]:
                raise GFSError("Copia histórica alterada.")
            try:
                old = json.loads(raw)
                historical = old["operations"]
                if (old["schema"] != 1 or old["root"] != self.root or old["root_id"] != d["root_id"]
                        or old.get("scope") != d.get("scope") or d["operations"][:len(historical)] != historical
                        or set(bindings) != {op["relative"] for op in historical}):
                    raise ValueError("archive")
                for rel, bind in bindings.items():
                    ops = [op for op in historical if op["relative"] == rel]
                    match = next(op for op in ops if op["id"] == bind["op"])
                    ref = match[bind["key"]]
                    if (bind["key"] not in ("before","after") or any(op["folder_id"] != match["folder_id"] for op in ops)
                            or (ref is None) != (bind["snapshot"] is None)):
                        raise ValueError("binding")
            except (TypeError, KeyError, ValueError, StopIteration, AttributeError) as exc:
                raise GFSError("El historial histórico no coincide con la copia preservada.") from exc
        ids = set()
        for op in d["operations"]:
            try:
                oid = op["id"]
                if not re.fullmatch(r"[a-f0-9]{32}", oid) or oid in ids:
                    raise ValueError("ID")
                ids.add(oid)
                if op["phase"] not in ("Pending", "Applied", "Restored", "Aborted", "Conflict"):
                    raise ValueError("phase")
                if op["kind"] not in ("restore", "apply"):
                    raise ValueError("kind")
                if op["temp"] not in (None, f".gfs-{oid}.tmp"):
                    raise ValueError("temp")
                rel = Path(op["relative"])
                if rel.is_absolute() or ".." in rel.parts or STATE in rel.parts or str(rel) != op["relative"]:
                    raise ValueError("relative")
                if not _valid_identity(op["folder_id"]):
                    raise ValueError("identity")
                if d["schema"] == 2:
                    if "folder_stable" in op:
                        if not _valid_stable(op["folder_stable"]):
                            raise ValueError("stable folder")
                    elif op["relative"] not in bindings or op["phase"] in ("Pending", "Conflict"):
                        raise ValueError("missing migrated folder")
                for k in ("before", "after", "original"):
                    s = op[k]
                    if s is not None:
                        data = _unb64(s["data"])
                        if len(data) > MAX_DIRECTORY or hashlib.sha256(data).hexdigest() != s["sha256"]:
                            raise ValueError("hash")
                        if "stable_id" in s and not _valid_stable(s["stable_id"]):
                            raise ValueError("stable file")
                        if d["schema"] == 2 and "folder_stable" in op and k in ("before", "after") and not _valid_stable(s.get("stable_id")):
                            raise ValueError("missing stable file")
                        if not _valid_identity(s["identity"]):
                            raise ValueError("file identity")
                        if any(type(s[f]) is not int for f in ("mode", "uid", "gid", "mtime_ns", "atime_ns", "ctime_ns")):
                            raise ValueError("metadata")
                        if (not 0 <= s["mode"] <= 0o777 or s["uid"] != os.geteuid()
                                or s["gid"] < 0 or not isinstance(s["xattrs"], dict)):
                            raise ValueError("permissions")
                        for attr, attr_value in s["xattrs"].items():
                            if not isinstance(attr, str):
                                raise ValueError("attribute")
                            _unb64(attr_value)
                op["batch"]; op["time"]
            except (TypeError, KeyError, ValueError, AttributeError) as exc:
                raise GFSError("Journal inválido; conservarlo y no modificar destinos.") from exc

    def save(self) -> None:
        if self.verify_location is not None:
            from .profile import read_file
            self.verify_location()
            try:
                current = read_file(self.fd, JOURNAL, MAX_JOURNAL)
            except FileNotFoundError:
                current = None
            if current != getattr(self, "raw", None):
                raise Conflict("Journal de laboratorio modificado externamente.")
        raw = json.dumps(self.data, ensure_ascii=True, indent=2, sort_keys=True).encode() + b"\n"
        if len(raw) > MAX_JOURNAL:
            raise GFSError("Journal de laboratorio demasiado grande.")
        name = f".journal-{uuid.uuid4().hex}.tmp"
        tmp = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW,
                      0o600, dir_fd=self.fd)
        try:
            _write_all(tmp, raw)
            os.fsync(tmp)
        except BaseException:
            os.close(tmp)
            with contextlib.suppress(OSError):
                os.unlink(name, dir_fd=self.fd)
            raise
        os.close(tmp)
        try:
            os.replace(name, JOURNAL, src_dir_fd=self.fd, dst_dir_fd=self.fd)
            os.fsync(self.fd)
            self.raw = raw
            if self.verify_location is not None:
                self.verify_location()
        except BaseException:
            with contextlib.suppress(OSError):
                os.unlink(name, dir_fd=self.fd)
            raise

    def folder_stable(self, op):
        return op.get("folder_stable") or self.data.get("legacy_bindings", {}).get(op["relative"], {}).get("folder")

    def bound_snapshot(self, op, key):
        snap = op[key]
        if snap is None or snap.get("stable_id") is not None:
            return snap
        binding = self.data.get("legacy_bindings", {}).get(op["relative"], {})
        if binding.get("op") == op["id"] and binding.get("key") == key:
            return {**snap, "stable_id": binding.get("snapshot")}
        return snap

    def guard(self, rel, folder):
        self.check_target(rel)
        for op in self.data["operations"]:
            known = self.folder_stable(op)
            if op["relative"] == rel and known != folder:
                raise Conflict("La ruta no identifica la misma carpeta registrada.")
            if known == folder and op["relative"] != rel:
                raise Conflict("Carpeta registrada en otra ubicación; no se sigue ni se reasigna.")

    def check_target(self, rel: str) -> None:
        if any(op["relative"] == rel and op["phase"] in ("Pending", "Conflict") for op in self.data["operations"]):
            raise Pending("Hay una operación pendiente o en conflicto; ejecuta recover y revisa el resultado.")

    def active(self, rel: str) -> dict[str, Any] | None:
        for op in reversed(self.data["operations"]):
            if op["relative"] != rel:
                continue
            if op["phase"] == "Applied":
                return op
            if op["phase"] == "Restored":
                return None
        return None
