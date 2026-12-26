"""Rutas XDG privadas. No sigue enlaces, no toca carpetas de destino."""
from __future__ import annotations
import contextlib
import os
from pathlib import Path
from . import backend as _backend
from .backend import DIR_FLAGS, GFSError, _open_dir_path

def _same_mount(first, second):
    return _backend._same_mount(first, second)
from .xdg_permissions import validate_directory

APP = "geofront-folder-studio"

def base(kind: str) -> Path:
    names={"data":("XDG_DATA_HOME",".local/share"),
           "config":("XDG_CONFIG_HOME",".config"),
           "state":("XDG_STATE_HOME",".local/state")}
    var, default=names[kind]
    home=Path.home()
    value=Path(os.environ.get(var,""))
    result=value if value.is_absolute() else home/default
    if not result.is_relative_to(home) or ".." in result.parts:
        raise GFSError(f"{var} debe estar dentro de tu carpeta personal para esta versión.")
    return result

@contextlib.contextmanager
def from_home(root_fd, home: Path, path: Path, *, create=False, private_roots=(), sync_created=False, scope="XDG", proven_gids=None):
    """Recorrido común perfil/instalador/Beta, anclado al descriptor HOME.

    Validar cada directorio antes de crear cualquier descendiente. La
    prueba de grupo solamente vive durante este recorrido; nunca se
    conserva entre operaciones, ni se usa para los datos privados.
    """
    if os.geteuid()==0:
        raise GFSError("No ejecutar con sudo/root.")
    if not path.is_absolute() or not path.is_relative_to(home) or ".." in path.parts:
        raise GFSError(f"Ruta {scope} fuera de HOME.")
    fd=os.dup(root_fd)
    proven=set() if proven_gids is None else proven_gids
    try:
        validate_directory(fd, home, private=any(home.is_relative_to(p) for p in private_roots),
                           proven_gids=proven,scope=scope)
        current=home
        for part in path.relative_to(home).parts:
            current=current/part
            if create:
                try:
                    os.mkdir(part,0o700,dir_fd=fd)
                    if sync_created:
                        os.fsync(fd)
                except FileExistsError:
                    pass
            try:
                nxt=os.open(part,DIR_FLAGS,dir_fd=fd)
            except OSError as exc:
                raise OSError(exc.errno,exc.strerror,str(current)) from exc
            os.close(fd);fd=nxt
            _same_mount(root_fd,fd)
            validate_directory(fd,current,private=any(current.is_relative_to(p) for p in private_roots),
                               proven_gids=proven,scope=scope)
        yield fd
    finally:
        os.close(fd)

@contextlib.contextmanager
def directory(path: Path, *, create=False, private_from: Path | None=None, scope="XDG", proven_gids=None):
    """Abrir/crear desde HOME, comprobando propietario, ACL y montaje."""
    home=Path.home()
    if not path.is_absolute() or not path.is_relative_to(home) or ".." in path.parts:
        raise GFSError(f"Ruta {scope} fuera de HOME.")
    fd=_open_dir_path(home)
    try:
        with from_home(fd,home,path,create=create,
                       private_roots=() if private_from is None else (private_from,),scope=scope,proven_gids=proven_gids) as target:
            yield target
    finally:
        os.close(fd)
