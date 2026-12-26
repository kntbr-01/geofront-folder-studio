"""Política única de permisos locales (no modifica permisos).

La excepción de escritura de grupo se aplica a objetos ordinarios: XDG,
paquete extraído, destinos seleccionados y sus metadatos. Solo un grupo
primario local exclusivo y demostrable. Nunca a datos privados de GEOFRONT.
"""
from __future__ import annotations

import errno
import grp
import os
import pwd
import re
import stat
from pathlib import Path

from .backend import GFSError, _open_dir_path, _read_all, _mount_id, DIR_FLAGS

MAX_ACCOUNT_FILE = 8 * 1024 * 1024
ACCOUNT_FILES = ("passwd", "group", "nsswitch.conf")
USERDB_DIRS = ("/etc/userdb", "/run/userdb", "/run/host/userdb", "/usr/lib/userdb")
# Estos servicios estándar no añaden cuentas locales de rango ordinario:
# DynamicUser usa 61184..65519; los otros son puentes/agregadores de NSS.
USERDB_SERVICES = frozenset(("io.systemd.DynamicUser", "io.systemd.NameServiceSwitch", "io.systemd.Multiplexer"))
ACL_NAMES = ("system.posix_acl_access", "system.posix_acl_default")


class XDGPermissionError(GFSError):
    """Denegación de permisos con diagnóstico de ámbito, sin autorreparación."""


class IdentityUncertain(ValueError):
    """No se puede establecer la exclusividad del grupo por la vía local."""


def _signature(st):
    return (st.st_dev, st.st_ino, st.st_uid, st.st_gid, st.st_mode,
            st.st_size, st.st_mtime_ns, st.st_ctime_ns, st.st_nlink)


def _trusted_file(name):
    """Leer una base local de cuentas root-owned por descriptor, sin enlaces."""
    if name not in ACCOUNT_FILES:
        raise IdentityUncertain("Archivo de identidades no reconocido.")
    root = _open_dir_path(Path("/etc"))
    try:
        parent = os.fstat(root)
        if parent.st_uid != 0 or parent.st_mode & 0o022:
            raise IdentityUncertain("/etc no tiene propiedad/permisos verificables.")
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=root)
        try:
            before = os.fstat(fd)
            if (not stat.S_ISREG(before.st_mode) or before.st_uid != 0
                    or before.st_mode & 0o022 or before.st_nlink != 1
                    or before.st_size > MAX_ACCOUNT_FILE):
                raise IdentityUncertain(f"/etc/{name} no tiene identidad/permisos verificables.")
            raw = _read_all(fd, MAX_ACCOUNT_FILE)
            after = os.fstat(fd)
            located = os.stat(name, dir_fd=root, follow_symlinks=False)
            if _signature(before) != _signature(after) or _signature(after) != _signature(located):
                raise IdentityUncertain(f"/etc/{name} cambió durante la comprobación.")
            # No usar el contenido de passwords de las bases de cuentas en mensajes.
            return raw.decode("utf-8", "strict"), _signature(after)
        finally:
            os.close(fd)
    finally:
        os.close(root)


def _policy(nss):
    """Solo configuraciones NSS locales enumerables, sin acciones personalizadas."""
    rules = {}
    for original in nss.splitlines():
        line = original.split("#", 1)[0].strip()
        if not line:
            continue
        key, sep, value = line.partition(":")
        key = key.strip()
        if key not in ("passwd", "group", "initgroups"):
            continue
        if not sep or key in rules:
            raise IdentityUncertain("Reglas NSS de cuentas duplicadas o ambiguas.")
        words = tuple(value.split())
        if words not in (("files",), ("files", "systemd")):
            raise IdentityUncertain(f"NSS {key} usa una fuente o regla no verificable localmente.")
        rules[key] = words
    if not {"passwd", "group"}.issubset(rules):
        raise IdentityUncertain("Faltan reglas NSS explícitas para usuarios o grupos.")
    return any("systemd" in words for words in rules.values())


def _root_directory_entries(path):
    """Leer directorio de servicios/registros de identidades, si existe."""
    try:
        fd = _open_dir_path(Path(path))
    except FileNotFoundError:
        return ()
    try:
        st = os.fstat(fd)
        if st.st_uid != 0 or st.st_mode & 0o022:
            raise IdentityUncertain(f"Fuente de identidades {path} no verificable.")
        names = sorted(os.listdir(fd))
        rows = []
        for name in names:
            s = os.stat(name, dir_fd=fd, follow_symlinks=False)
            rows.append((name, s.st_uid, s.st_mode, s.st_ino, s.st_ctime_ns))
        if _signature(st) != _signature(os.fstat(fd)):
            raise IdentityUncertain(f"Fuente de identidades {path} cambió durante la comprobación.")
        return tuple(rows)
    finally:
        os.close(fd)


def _systemd_snapshot():
    """No aceptar proveedores UserDB adicionales ni registros drop-in."""
    # NSS permite variables que pueden cambiar la enumeración. No confiar
    # en una vista filtrada por el entorno del proceso.
    if any(key.startswith(("SYSTEMD_NSS_", "SYSTEMD_USERDB_")) for key in os.environ):
        raise IdentityUncertain("Hay variables de entorno que pueden alterar la consulta de identidades systemd.")
    result = []
    for path in USERDB_DIRS:
        entries = _root_directory_entries(path)
        # Rechazar fuentes adicionales de identidades, incluso si NSS las omite.
        if entries:
            raise IdentityUncertain(f"Hay registros adicionales de identidades en {path}.")
        result.append((path, entries))
    path = "/run/systemd/userdb"
    entries = _root_directory_entries(path)
    for name, owner, mode, _, _ in entries:
        if name not in USERDB_SERVICES or owner != 0 or not stat.S_ISSOCK(mode):
            raise IdentityUncertain(f"Proveedor UserDB adicional o no verificable: {name}.")
    result.append((path, entries))
    return tuple(result)


def _number(value):
    if not re.fullmatch(r"[0-9]+", value):
        raise IdentityUncertain("Identificador de cuenta no numérico o ambiguo.")
    n = int(value)
    if n > 4294967294:
        raise IdentityUncertain("Identificador de cuenta fuera de rango.")
    return n


def _account_rows(raw, *, groups):
    result = []
    names = set()
    for line in raw.splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split(":")
        if len(parts) != (4 if groups else 7) or not parts[0] or parts[0][0] in "+-":
            raise IdentityUncertain("Base local de cuentas no ordinaria o incompleta.")
        name = parts[0]
        if name in names:
            raise IdentityUncertain("Nombre de cuenta o grupo duplicado en base local.")
        names.add(name)
        if groups:
            members = tuple(parts[3].split(",")) if parts[3] else ()
            if any(not m for m in members) or len(set(members)) != len(members):
                raise IdentityUncertain("Lista local de miembros ambigua.")
            result.append((name, _number(parts[2]), frozenset(members)))
        else:
            result.append((name, _number(parts[2]), _number(parts[3])))
    if not result:
        raise IdentityUncertain("Base local de cuentas vacía.")
    return result


def _user_row(p):
    return (p.pw_name, p.pw_uid, p.pw_gid)


def _group_row(g):
    return (g.gr_name, g.gr_gid, frozenset(g.gr_mem))


def _exclusive_user(rows, uid, gid):
    matches = [r for r in rows if r[1] == uid or r[2] == gid]
    if len(matches) != 1 or matches[0][1:] != (uid, gid):
        raise IdentityUncertain(f"El GID {gid} no es exclusivamente el grupo primario de esta cuenta, o el UID es ambiguo.")
    own = matches[0]
    if sum(r[0] == own[0] for r in rows) != 1:
        raise IdentityUncertain("El nombre de la cuenta es ambiguo.")
    return own


def _exclusive_group(rows, gid, username):
    matches = [r for r in rows if r[1] == gid]
    if len(matches) != 1:
        raise IdentityUncertain(f"El GID {gid} no tiene exactamente un grupo verificable.")
    own = matches[0]
    if sum(r[0] == own[0] for r in rows) != 1 or own[2] - {username}:
        raise IdentityUncertain(f"El GID {gid} tiene miembros adicionales o un nombre de grupo ambiguo.")
    return own


def _proc_visibility(root):
    """No confiar en una enumeración de procesos limitada por hidepid."""
    active_id = _mount_id(root)
    with open("/proc/self/mountinfo", encoding="utf-8", errors="surrogateescape") as stream:
        matches = [line.split() for line in stream if line.split(" ", 1)[0] == str(active_id)]
    if len(matches) != 1:
        raise IdentityUncertain("No se pudo identificar la instancia activa de /proc.")
    parts = matches[0]
    sep = parts.index("-")
    if len(parts) <= sep + 3 or parts[4] != "/proc" or parts[sep + 1] != "proc":
        raise IdentityUncertain("La vista de procesos no corresponde a procfs verificable.")
    options = parts[5].split(",") + parts[sep + 3].split(",")
    if any(v.startswith("hidepid=") and v.split("=", 1)[1] not in ("0", "off") for v in options):
        raise IdentityUncertain("La visibilidad de procesos está restringida (hidepid); no se puede revisar el grupo activo.")


def _foreign_group_credentials(raw, uid, gid):
    rows = {}
    for line in raw.decode("utf-8", "replace").splitlines():
        key, sep, values = line.partition(":")
        if sep and key in ("Uid", "Gid", "Groups"):
            if key in rows:
                raise IdentityUncertain("Credenciales de proceso ambiguas.")
            rows[key] = tuple(_number(x) for x in values.split())
    if set(rows) != {"Uid", "Gid", "Groups"} or len(rows["Uid"]) != 4 or len(rows["Gid"]) != 4:
        raise IdentityUncertain("No se pudieron leer las credenciales de un proceso.")
    # Los administradores pueden acceder de todas formas y quedan fuera
    # del modelo. Sí detectar credenciales retenidas por otra cuenta.
    return (gid in (*rows["Gid"], *rows["Groups"])
            and any(value not in (0, uid) for value in rows["Uid"]))


def _check_active_credentials(uid, gid):
    """Rechazar si otra cuenta visible aún utiliza el GID en un proceso.

    Complementa la base de cuentas: retirar un miembro no revoca los
    grupos suplementarios de procesos antiguos. No leer cmdline/environ.
    """
    root = _open_dir_path(Path("/proc"))
    try:
        _proc_visibility(root)
        for name in os.listdir(root):
            if not name.isascii() or not name.isdecimal():
                continue
            try:
                process = os.open(name, DIR_FLAGS, dir_fd=root)
                try:
                    fd = os.open("status", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=process)
                    try:
                        raw = _read_all(fd, 65536)
                    finally:
                        os.close(fd)
                    if _foreign_group_credentials(raw, uid, gid):
                        raise IdentityUncertain(f"Otro usuario conserva el GID {gid} en credenciales de un proceso activo.")
                finally:
                    os.close(process)
            except (FileNotFoundError, ProcessLookupError):
                # El proceso ya terminó; no tiene credenciales activas.
                continue
        _proc_visibility(root)
    finally:
        os.close(root)


def prove_private_primary_group(gid):
    """Demostrar la excepción con datos locales y la vista NSS actual.

    No se confía en gid==uid, nombre coincidente, una sola consulta de
    getent, ni una lista gr_mem vacía. No persiste ninguna autorización.
    """
    try:
        uid = os.geteuid()
        # Rango conservador de cuentas locales ordinarias; fuera del rango
        # DynamicUser incluso cuando NSS incluye systemd.
        if not (1000 <= uid < 61184 and 1000 <= gid < 61184):
            raise IdentityUncertain("UID/GID fuera del rango local ordinario admitido para la excepción.")
        if os.getresuid() != (uid, uid, uid) or os.getresgid() != (gid, gid, gid):
            raise IdentityUncertain("El GID del objeto no coincide con las credenciales primarias inequívocas del proceso.")
        snapshots = {name: _trusted_file(name) for name in ACCOUNT_FILES}
        systemd = _policy(snapshots["nsswitch.conf"][0])
        services = _systemd_snapshot() if systemd else None
        local_users = _account_rows(snapshots["passwd"][0], groups=False)
        local_groups = _account_rows(snapshots["group"][0], groups=True)
        owner = _exclusive_user(local_users, uid, gid)
        group = _exclusive_group(local_groups, gid, owner[0])
        # Una contraseña de grupo real visible en /etc/group constituye
        # otra vía de obtención de credenciales, no asociada a gr_mem.
        # Las marcas habituales x/!/!!/* o vacío son los valores normales
        # de cuentas locales; gshadow pertenece al administrador.
        for line in snapshots["group"][0].splitlines():
            if line.split(":", 1)[0] == group[0]:
                if line.split(":")[1] not in ("x", "!", "!!", "*", ""):
                    raise IdentityUncertain("El grupo tiene una contraseña explícita no evaluable.")
        users = [_user_row(p) for p in pwd.getpwall()]
        groups = [_group_row(g) for g in grp.getgrall()]
        if not set(local_users).issubset(users) or not set(local_groups).issubset(groups):
            raise IdentityUncertain("La enumeración NSS está incompleta o no coincide con las bases locales.")
        if _exclusive_user(users, uid, gid) != owner or _exclusive_group(groups, gid, owner[0]) != group:
            raise IdentityUncertain("Las identidades de cuenta y grupo de NSS no coinciden con la base local.")
        if _user_row(pwd.getpwuid(uid)) != owner or _user_row(pwd.getpwnam(owner[0])) != owner:
            raise IdentityUncertain("La consulta directa de UID/nombre no coincide con la enumeración.")
        if _group_row(grp.getgrgid(gid)) != group or _group_row(grp.getgrnam(group[0])) != group:
            raise IdentityUncertain("La consulta directa de GID/nombre no coincide con la enumeración.")
        # Además de los miembros explícitos, consultar grupos suplementarios
        # que NSS podría obtener mediante initgroups.
        for name, user_id, primary in users:
            memberships = os.getgrouplist(name, primary)
            if primary not in memberships:
                raise IdentityUncertain("Consulta incompleta de grupos suplementarios.")
            if gid in memberships and (name, user_id, primary) != owner:
                raise IdentityUncertain(f"El GID {gid} tiene otra cuenta con acceso primario o suplementario.")
        _check_active_credentials(uid, gid)
        if any(_trusted_file(name) != snapshots[name] for name in ACCOUNT_FILES):
            raise IdentityUncertain("Las bases de cuentas cambiaron durante la comprobación.")
        if systemd and _systemd_snapshot() != services:
            raise IdentityUncertain("Las fuentes de identidades systemd cambiaron durante la comprobación.")
        return
    except IdentityUncertain:
        raise
    except (OSError, RuntimeError, ValueError, KeyError, GFSError, OverflowError) as exc:
        # libc/NSS puede ocultar errores de enumeración; la comparación con
        # los archivos locales es obligatoria. Un error visible nunca autoriza.
        raise IdentityUncertain(f"No se pudo verificar de forma concluyente la identidad del GID {gid} ({type(exc).__name__}).") from exc


def _deny(path, reason, *, scope="XDG", kind="Directorio"):
    return XDGPermissionError(
        f"{kind} {scope} inseguro: {path}. {reason} "
        "No se han cambiado sus permisos. Consulta la guía de permisos 1.0.0; "
        "revisa la ruta y sus ACL antes de autorizar cualquier solución manual."
    )


def acl_name(name):
    return name in ACL_NAMES or (name.startswith(("system.", "security.", "trusted.")) and "acl" in name.lower())


def _acl_check(fd, path):
    """Ausencia comprobable; no interpretar ACL complejas ni ignorar errores."""
    try:
        if any(acl_name(n) for n in os.listxattr(fd)):
            raise _deny(path, "Hay ACL de acceso, heredadas/default o de un tipo no evaluado; no se aceptan automáticamente.")
        # Una ACL default solo puede existir en un directorio.
        names = ACL_NAMES if stat.S_ISDIR(os.fstat(fd).st_mode) else ("system.posix_acl_access",)
        for name in names:
            try:
                os.getxattr(fd, name)
            except OSError as exc:
                if exc.errno == errno.ENODATA:
                    continue
                raise
            raise _deny(path, "Hay una ACL de acceso o default; no se aceptan automáticamente.")
    except OSError as exc:
        raise _deny(path, f"No se pudo verificar la ausencia de ACL ({exc.strerror or exc}); se mantiene el bloqueo.") from exc


def _validate_object(fd, path, *, private, proven_gids, scope, regular):
    kind = "Archivo" if regular else "Directorio"
    def deny(reason):
        return _deny(path, reason, scope=scope, kind=kind)
    def acl():
        try:
            _acl_check(fd, path)
        except XDGPermissionError as exc:
            if scope == "XDG" and not regular:
                raise
            raise deny(f"ACL no verificable: {exc}") from exc
    st = os.fstat(fd)
    if st.st_uid != os.geteuid():
        raise deny("No pertenece al usuario de esta sesión.")
    if not (stat.S_ISREG(st.st_mode) and st.st_nlink == 1 if regular else stat.S_ISDIR(st.st_mode)):
        raise deny("No es un objeto ordinario; archivos especiales y enlaces duros no admitidos.")
    if st.st_mode & 0o002:
        raise deny("Tiene escritura para otros usuarios (o+w).")
    if private and stat.S_IMODE(st.st_mode) & 0o077:
        raise deny("Los datos internos de GEOFRONT deben seguir siendo privados (sin permisos de grupo/otros).")
    if (regular or st.st_mode & 0o020) and st.st_mode & (stat.S_ISUID | stat.S_ISGID | stat.S_ISVTX):
        raise deny("Tiene permisos especiales no evaluados.")
    acl()
    if st.st_mode & 0o020:
        if proven_gids is None or st.st_gid not in proven_gids:
            try:
                prove_private_primary_group(st.st_gid)
            except IdentityUncertain as exc:
                raise deny(f"No se ha demostrado que el grupo con escritura sea privado (GID {st.st_gid}). {exc}") from exc
            if proven_gids is not None:
                proven_gids.add(st.st_gid)
    def security_signature(value):
        return (value.st_dev, value.st_ino, value.st_uid, value.st_gid, value.st_mode,
                value.st_nlink if regular else None)
    after = os.fstat(fd)
    if security_signature(st) != security_signature(after):
        raise deny("Los permisos o la identidad cambiaron durante la comprobación.")
    if st.st_ctime_ns != after.st_ctime_ns:
        acl()
        checked = os.fstat(fd)
        if security_signature(st) != security_signature(checked) or checked.st_ctime_ns != after.st_ctime_ns:
            raise deny("Los permisos o la identidad cambiaron durante la comprobación.")
        after = checked
    return after


def validate_directory(fd, path, *, private=False, proven_gids=None, scope="XDG"):
    """Grupo privado solo en rutas ordinarias; la prueba vive un recorrido."""
    return _validate_object(fd, path, private=private, proven_gids=proven_gids, scope=scope, regular=False)


def validate_regular(fd, path, *, private=False, proven_gids=None, scope="del paquete"):
    return _validate_object(fd, path, private=private, proven_gids=proven_gids, scope=scope, regular=True)


def validate_preserved_metadata(metadata, path):
    """No publicar ni preparar un respaldo que hoy otorgaría acceso inseguro."""
    mode = metadata["mode"]
    if metadata["uid"] != os.geteuid() or mode & 0o7002 or any(acl_name(n) for n in metadata["xattrs"]):
        raise _deny(path, "El respaldo contiene permisos, propietario o ACL no admitidos. Se conserva para revisión.", scope="de metadatos", kind="Archivo")
    if mode & 0o020:
        try:
            prove_private_primary_group(metadata["gid"])
        except IdentityUncertain as exc:
            raise _deny(path, f"El grupo del respaldo no es demostrablemente privado. {exc}", scope="de metadatos", kind="Archivo") from exc
