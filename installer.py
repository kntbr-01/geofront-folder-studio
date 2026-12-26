#!/usr/bin/env python3
"""Instalador privado, sin red ni sudo. Solo código de esta versión y su .desktop."""
from __future__ import annotations
from gfs.i18n import tr, detail, initialize
from gfs.translations import DESKTOP_TEXT
import argparse
import contextlib
import fcntl
import functools
import uuid
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from gfs.backend import GFSError, _identity, _read_all, _write_all, _same_mount, _open_dir_path
from gfs.xdg import APP, base, directory
from gfs.xdg_permissions import validate_directory, validate_regular, prove_private_primary_group, IdentityUncertain

VERSION="1.0.0"
DESKTOP="io.geofront.FolderStudio.v100.desktop"
SERVICE="io.geofront.FolderStudio.v100.servicemenu.desktop"
MARKER=".geofront-installed.json"
SOURCE=Path(__file__).absolute().parent

def paths():
    data=base("data")
    root=data/APP
    return root,root/"program"/VERSION,data/"applications"/DESKTOP

def service_path():
    return base("data")/"kio"/"servicemenus"/SERVICE

def localized_entry(field,key):
    en,es=DESKTOP_TEXT[key]
    return f"{field}={en}\n{field}[es]={es}\n"

def desktop_text(program):
    # Evitar ambigüedades de la gramática Exec, admitir espacios.
    value=str(program)
    if any(ord(c)<32 or ord(c)==127 for c in value) or any(c in value for c in '\\\"$`%\r\n\t'):
        raise GFSError("La ruta de instalación contiene caracteres no admitidos en Exec.")
    return (f"[Desktop Entry]\nType=Application\nName=GEOFRONT Folder Studio · 1.0.0\n"
            + localized_entry("Comment","comment") +
            f'Exec="{program}/iniciar.sh"\nIcon={program}/assets/geofront-app.svg\n'
            "Terminal=false\nCategories=Graphics;\nStartupNotify=false\n"
            "StartupWMClass=geofront-folder-studio\nX-Geofront-Version=1.0.0\n"
            "Actions=Gestionar;\n\n[Desktop Action Gestionar]\n"
            + localized_entry("Name","manage") +
            f'Exec="{program}/iniciar.sh" --gestionar\n').encode()

def service_text(program):
    # La acción entrega URL independientes, no un comando construido desde
    # la selección ni copias temporales de recursos remotos.
    desktop_text(program)
    return (f"[Desktop Entry]\nType=Service\nName=GEOFRONT Folder Studio\nMimeType=inode/directory;\n"
            "Actions=geofrontPersonalizar;\nX-KDE-Protocols=file\n"
            "X-KDE-MinNumberOfUrls=1\nX-KDE-MaxNumberOfUrls=32\nX-KDE-Priority=TopLevel\n"
            "\n[Desktop Action geofrontPersonalizar]\n"
            + localized_entry("Name","action") +
            f'Icon={program}/assets/geofront-app.svg\nExec="{program}/iniciar.sh" --dolphin %U\n').encode()

@contextlib.contextmanager
def entry_dir(path,*,create=False):
    with directory(path,create=create) as fd:
        home=_open_dir_path(Path.home())
        try:
            _same_mount(home,fd)
        finally:
            os.close(home)
        yield fd

def entry_bytes(fd,name):
    try:
        st=os.stat(name,dir_fd=fd,follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or st.st_nlink!=1 or st.st_mode&0o022 or st.st_size>65536:
        raise GFSError("Entrada de menú ajena o insegura: "+name)
    r=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=fd)
    try:
        a=validate_regular(r,name,scope="de acceso gestionado");
        if a.st_mode&0o022:
            raise GFSError("Entrada de menú ajena o insegura: "+name)
        payload=_read_all(r,65536); z=os.fstat(r)
        current=os.stat(name,dir_fd=fd,follow_symlinks=False)
        if _identity(a)!=_identity(st) or _identity(a)!=_identity(current) or a.st_ctime_ns!=z.st_ctime_ns or z.st_ctime_ns!=current.st_ctime_ns:
            raise GFSError("Entrada de menú cambió durante lectura.")
        return payload
    finally:
        os.close(r)

def publish_entry(fd,name,payload,mode):
    tmp=".geofront-"+uuid.uuid4().hex+".tmp"
    w=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=fd)
    linked=False
    try:
        try:
            try:
                _write_all(w,payload);os.fchmod(w,mode);os.fsync(w)
            finally:
                os.close(w)
            os.link(tmp,name,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
            linked=True
        finally:
            os.unlink(tmp,dir_fd=fd)
        os.fsync(fd)
    except BaseException:
        if linked:
            with contextlib.suppress(OSError,GFSError):
                remove_entry(fd,name,payload)
        raise

def verify_entry(fd,name,payload):
    actual=entry_bytes(fd,name)
    if actual is not None and actual!=payload:
        raise GFSError("Entrada de menú modificada; no se sobrescribe ni elimina: "+name)
    return actual is not None

def remove_entry(fd,name,payload):
    if verify_entry(fd,name,payload):
        os.unlink(name,dir_fd=fd)
        os.fsync(fd)

MAX_FILE = 16 * 1024 * 1024
MAX_PACKAGE = 64 * 1024 * 1024
MAX_MANIFEST = 256 * 1024

@contextlib.contextmanager
def source_dir(source, *, private=False, proven_gids=None):
    source=Path(source).absolute()
    internal=next((base(k)/APP for k in ("data","config","state") if source.is_relative_to(base(k)/APP)),None)
    if internal is not None and not private:
        raise GFSError("Extrae el paquete en una carpeta ordinaria de HOME, fuera de los datos internos de GEOFRONT.")
    private_root=internal if internal is not None else source
    with directory(source,private_from=private_root if private else None,
                   scope="del programa" if private else "del paquete",proven_gids=proven_gids) as fd:
        yield fd

def regular(path,limit=MAX_FILE,*,source=None,private=False,proven_gids=None):
    """Lectura acotada, anclada a HOME, sin enlaces ni cruces de montaje."""
    path=Path(path).absolute()
    source=Path(source).absolute() if source is not None else path.parent
    parts=path.relative_to(source).parts
    if not parts or ".." in parts:
        raise GFSError("Ruta de archivo no admitida.")
    proof=set() if proven_gids is None else proven_gids
    scope="del programa" if private else "del paquete"
    with source_dir(source,private=private,proven_gids=proof) as root:
        fd=os.dup(root)
        try:
            current_path=source
            for part in parts[:-1]:
                current_path=current_path/part
                nxt=os.open(part,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=fd)
                os.close(fd);fd=nxt
                _same_mount(root,fd)
                validate_directory(fd,current_path,private=private,proven_gids=proof,scope=scope)
            name=parts[-1]
            initial=os.stat(name,dir_fd=fd,follow_symlinks=False)
            if not stat.S_ISREG(initial.st_mode):
                raise GFSError(f"Archivo no ordinario: {path}")
            r=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=fd)
            try:
                _same_mount(root,r)
                a=validate_regular(r,path,private=private,proven_gids=proof,scope=scope)
                if a.st_size>limit:
                    raise GFSError(f"Archivo no ordinario, ajeno o demasiado grande: {name}")
                payload=_read_all(r,limit);z=os.fstat(r)
                current=os.stat(name,dir_fd=fd,follow_symlinks=False)
                def signature(st):
                    return (_identity(st),st.st_ctime_ns,st.st_mtime_ns,st.st_size,st.st_mode,st.st_uid,st.st_gid,st.st_nlink)
                if signature(initial)!=signature(a) or signature(a)!=signature(z) or signature(z)!=signature(current):
                    raise GFSError("Archivo cambió durante lectura.")
                return payload
            finally:
                os.close(r)
        finally:
            os.close(fd)

def manifest(source,*,private=False):
    source=Path(source).absolute()
    proof=set()
    raw=regular(source/"MANIFEST.sha256",MAX_MANIFEST,source=source,private=private,proven_gids=proof)
    entries={}
    total=0
    for line in raw.decode("utf-8").splitlines():
        digest,sep,name=line.partition("  ")
        if name.startswith("./"):
            name=name[2:]
        p=Path(name)
        if (not sep or len(digest)!=64 or any(c not in "abcdef0123456789" for c in digest)
            or not name or p.is_absolute() or any(x in ("",".","..") for x in name.split("/"))
            or any(ord(c)<32 or ord(c)==127 or c=="\\" for c in name)
            or name in entries or name in ("MANIFEST.sha256",MARKER) or len(entries)>=1024):
            raise GFSError("Manifiesto inválido.")
        if any(str(parent) in entries for parent in p.parents) or any(Path(x).is_relative_to(p) for x in entries):
            raise GFSError("Rutas incompatibles en manifiesto.")
        payload=regular(source/p,source=source,private=private,proven_gids=proof)
        total+=len(payload)
        if total>MAX_PACKAGE or hashlib.sha256(payload).hexdigest()!=digest:
            raise GFSError(f"Paquete alterado o demasiado grande: {p}")
        entries[name]=digest
    for required in ("iniciar.sh","bootstrap.py","diagnostico.sh","comprobar_xdg.py","gfs/xdg_permissions.py","gfs/xdg.py","GUIA_INSTALACION.html","gfs_gui.py","assets/geofront-app.svg","installer.py","desinstalar.sh","setup_gui.py","gfs/setup_gui.py","gfs/ux_messages.py","gfs/i18n.py","gfs/translations.py","INSTALLATION_GUIDE.html"):
        if required not in entries:
            raise GFSError("Paquete incompleto.")
    _reprove(proof)
    return raw,entries

def _reprove(gids):
    for gid in gids:
        try:
            prove_private_primary_group(gid)
        except IdentityUncertain as exc:
            raise GFSError(f"Ya no se demuestra la exclusividad del grupo del paquete (GID {gid}). No se han cambiado sus permisos. {exc}") from exc

@contextlib.contextmanager
def operation_lock():
    """Serializa únicamente los gestores 1.0.0; jamás bloquea ni cambia el journal."""
    root,_,_=paths()
    with directory(root,create=True,private_from=root) as fd:
        home=_open_dir_path(Path.home())
        try:
            _same_mount(home,fd)
        finally:
            os.close(home)
        lock=os.open(".installer.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,0o600,dir_fd=fd)
        try:
            st=os.fstat(lock)
            if (not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or st.st_nlink!=1
                or stat.S_IMODE(st.st_mode)!=0o600):
                raise GFSError("Bloqueo del instalador inseguro.")
            _same_mount(fd,lock)
            validate_regular(lock,".installer.lock",private=True,scope="del instalador")
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise GFSError("Otro gestor GEOFRONT está trabajando. Ciérralo y vuelve a comprobar.") from exc
            yield
        finally:
            os.close(lock)

def managed(function):
    @functools.wraps(function)
    def wrapped(*args,**kwargs):
        with operation_lock():
            return function(*args,**kwargs)
    return wrapped

def marker(program):
    return {"app":APP,"version":VERSION,"program":str(program)}

def lab_status():
    """Validar la raíz por descriptor; False si no existe. No escribe."""
    from gfs.backend import DIR_FLAGS, _owned_dir
    home=_open_dir_path(Path.home())
    try:
        validate_directory(home,Path.home(),scope="HOME")
        try:
            fd=os.open("GFS-PRUEBA",DIR_FLAGS,dir_fd=home)
        except FileNotFoundError:
            return False
        try:
            _owned_dir(fd)
            _same_mount(home,fd)
            validate_directory(fd,Path.home()/"GFS-PRUEBA",scope="del laboratorio")
        finally:
            os.close(fd)
        return True
    finally:
        os.close(home)

def prepare_lab(*,confirmed=False):
    """Solo crear la carpeta de laboratorio fija tras aceptar instalación.
    Si hay copias históricas y falta la raíz, no adoptar otra identidad.
    """
    if os.geteuid()==0 or not confirmed:
        raise GFSError("Crear el laboratorio requiere confirmación sin administrador.")
    if lab_status():
        return False
    state=base("state")/APP/"labs"
    try:
        with directory(state,private_from=state.parent) as fd:
            if os.listdir(fd):
                raise GFSError("Falta GFS-PRUEBA pero hay historial de laboratorio. Recupera la carpeta original antes de continuar.")
    except FileNotFoundError:
        pass
    from gfs.backend import DIR_FLAGS, _owned_dir
    home=_open_dir_path(Path.home())
    try:
        _owned_dir(home)
        validate_directory(home,Path.home(),scope="HOME")
        os.mkdir("GFS-PRUEBA",0o700,dir_fd=home)
        # Revalidar el objeto recién creado sin seguir enlaces.
        fd=os.open("GFS-PRUEBA",DIR_FLAGS,dir_fd=home)
        try:
            _owned_dir(fd);_same_mount(home,fd)
            validate_directory(fd,Path.home()/"GFS-PRUEBA",scope="del laboratorio")
        finally:
            os.close(fd)
        os.fsync(home)
        return True
    finally:
        os.close(home)

def status():
    """Solo lectura: no crea ubicaciones ni hace reparaciones."""
    root,program,desktop=paths()
    service=service_path()
    installed=program.exists() or program.is_symlink()
    if installed:
        verify_program(root,program)
    entries=[]
    for path,wanted in ((desktop,desktop_text(program)),(service,service_text(program))):
        try:
            with entry_dir(path.parent) as fd:
                present=verify_entry(fd,path.name,wanted)
                if present and not installed:
                    raise GFSError("Entrada de menú sin instalación verificable.")
                if present and path==service and not os.stat(path.name,dir_fd=fd,follow_symlinks=False).st_mode&0o100:
                    present=False
                entries.append(present)
        except FileNotFoundError:
            entries.append(False)
    return {"installed":installed,"launcher":entries[0],"dolphin":entries[1],
            "previous":any((root/"program"/v).is_dir() for v in ("0.5.2","0.5.1","0.5","0.4","0.3"))}

def install(source=SOURCE):
    # No crear datos del instalador si una base XDG existente no es segura.
    for kind in ("data","config","state"):
        try:
            app_root=base(kind)/APP
            with directory(app_root,create=False,private_from=app_root):
                pass
        except FileNotFoundError:
            pass
    return _install(source)

@managed
def _install(source=SOURCE):
    source=Path(source).absolute()
    root,program,desktop=paths()
    service=service_path()
    desired=desktop_text(program); action=service_text(program)
    raw,entries=manifest(source)
    with directory(root/"program",create=True,private_from=root) as pf, entry_dir(desktop.parent,create=True) as df, entry_dir(service.parent,create=True) as sf:
        home=_open_dir_path(Path.home())
        try:
            _same_mount(home,pf)
        finally:
            os.close(home)
        if program.exists() or program.is_symlink() or entry_bytes(df,desktop.name) is not None or entry_bytes(sf,service.name) is not None:
            raise GFSError("Ya existe esta versión 1.0.0 o una de sus entradas de menú. No se sobrescribe.")
        prepare_lab(confirmed=True)
        stage=Path(tempfile.mkdtemp(prefix=".install-",dir=program.parent))
        published=False
        try:
            copy_proof=set()
            if regular(source/"MANIFEST.sha256",MAX_MANIFEST,source=source,proven_gids=copy_proof)!=raw:
                raise GFSError("El manifiesto cambió antes de copiar.")
            for name in entries:
                target=stage/name
                # Los directorios nuevos del programa son privados incluso con umask 0002.
                # Path.mkdir(parents=True) crearía los intermedios según la umask.
                for parent in reversed(Path(name).parents):
                    if parent != Path("."):
                        (stage/parent).mkdir(mode=0o700,exist_ok=True)
                payload=regular(source/name,source=source,proven_gids=copy_proof)
                if hashlib.sha256(payload).hexdigest()!=entries[name]:
                    raise GFSError(f"El paquete cambió durante la copia: {name}")
                with target.open("xb") as stream:
                    stream.write(payload);stream.flush()
                    os.fchmod(stream.fileno(),0o700 if name.endswith(".sh") or name=="gfs_gui.py" else 0o600)
                    os.fsync(stream.fileno())
            for name,payload in (("MANIFEST.sha256",raw),(MARKER,json.dumps(marker(program),sort_keys=True).encode())):
                with (stage/name).open("xb") as stream:
                    stream.write(payload);stream.flush();os.fchmod(stream.fileno(),0o600);os.fsync(stream.fileno())
            if regular(source/"MANIFEST.sha256",MAX_MANIFEST,source=source)!=raw:
                raise GFSError("El manifiesto cambió durante la copia.")
            _reprove(copy_proof)
            verify_program(root,stage,expected_program=program)
            # Persistir los directorios de la copia antes de publicar.
            for path,dirs,files in os.walk(stage,topdown=False):
                with source_dir(Path(path),private=True) as fd:
                    os.fsync(fd)
            # RENAME_NOREPLACE: no reemplaza ni siquiera un directorio vacío
            # que aparezca entre comprobación y publicación.
            from gfs.beta import _rename
            with directory(program.parent,private_from=root) as pfd:
                _rename(pfd,stage.name,program.name,1)
                published=True
                os.fsync(pfd)
            publish_entry(df,desktop.name,desired,0o644)
            publish_entry(sf,service.name,action,0o700)
        except (GFSError,OSError,ValueError,TypeError) as exc:
            if published:
                # Publicado íntegramente: conservarlo con los accesos que ya
                # llegaron a publicarse. El siguiente gestor puede reparar
                # los que falten sin borrar ni recrear el programa.
                raise GFSError("Programa publicado; instalación de accesos incompleta. "
                               "Vuelve a abrir el gestor y revisa Reparar accesos si está disponible. "
                               f"Detalle: {exc}") from exc
            raise
        finally:
            if stage.exists():
                shutil.rmtree(stage)
    return (f"Instalación completada.\n\nBusca GEOFRONT Folder Studio · 1.0.0 en el menú KDE.\n"
            f"Dolphin: clic derecho sobre carpetas → Personalizar con GEOFRONT · 1.0.0.\n"
            f"Programa: {program}\nMenú contextual: {service}\n"
            "Datos y respaldos se conservan al desinstalar. Si el menú no aparece, reabre Dolphin.\n"
            "La carpeta de pruebas está preparada. Las instalaciones anteriores, si existen, siguen disponibles.")

def verify_program(root,program,*,expected_program=None):
    with directory(program,private_from=root) as fd:
        home=_open_dir_path(Path.home())
        try:
            _same_mount(home,fd)
        finally:
            os.close(home)
        if json.loads(regular(program/MARKER,65536,source=program,private=True))!=marker(expected_program or program):
            raise GFSError("Instalación no reconocida; no se modifica.")
        _,entries=manifest(program,private=True)
        expected=set(entries)|{"MANIFEST.sha256",MARKER}
        allowed_dirs={str(parent) for name in expected for parent in Path(name).parents if str(parent)!="."}
        actual=set(); actual_dirs=set()
        def walk(parent_fd,prefix=""):
            for name in os.listdir(parent_fd):
                rel=prefix+name
                st=os.stat(name,dir_fd=parent_fd,follow_symlinks=False)
                if stat.S_ISDIR(st.st_mode):
                    if rel not in allowed_dirs:
                        raise GFSError("Directorio ajeno en el programa; no se modifica.")
                    child=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW|os.O_CLOEXEC,dir_fd=parent_fd)
                    try:
                        _same_mount(fd,child)
                        current=validate_directory(child,program/rel,private=True,scope="del programa")
                        if _identity(st)!=_identity(current):
                            raise GFSError("Directorio del programa inseguro.")
                        actual_dirs.add(rel);walk(child,rel+"/")
                    finally:
                        os.close(child)
                elif stat.S_ISREG(st.st_mode) and rel in expected:
                    actual.add(rel)
                else:
                    raise GFSError("Hay archivos ajenos o modificados en el programa. No se modifica.")
        walk(fd)
        if actual!=expected or actual_dirs!=allowed_dirs:
            raise GFSError("Hay archivos ajenos o modificados en el programa. No se modifica.")

def uninstall():
    _,program,desktop=paths()
    if not any(p.exists() or p.is_symlink() for p in (program,desktop,service_path())):
        return "La versión 1.0.0 no está instalada. No se han eliminado datos."
    return _uninstall()

@managed
def _uninstall():
    root,program,desktop=paths()
    service=service_path()
    if not program.exists() and not program.is_symlink():
        if any(p.exists() or p.is_symlink() for p in (desktop,service)):
            raise GFSError("Entrada de menú sin instalación verificable; no se elimina automáticamente.")
        return "La versión 1.0.0 no está instalada. No se han eliminado datos."
    verify_program(root,program)
    # Si un menú se retiró previamente, no recrear su directorio.
    with contextlib.ExitStack() as stack:
        entries=[]
        for path,wanted in ((desktop,desktop_text(program)),(service,service_text(program))):
            try:
                fd=stack.enter_context(entry_dir(path.parent))
            except FileNotFoundError:
                continue
            if verify_entry(fd,path.name,wanted):
                entries.append((fd,path.name,wanted))
        for fd,name,wanted in entries:
            remove_entry(fd,name,wanted)
        # Retirar atómicamente de la ruta pública. Si la limpieza se interrumpe,
        # no hay programa parcialmente borrado en la ruta de lanzamiento.
        from gfs.beta import _rename
        retired=program.parent/(".retired-"+uuid.uuid4().hex)
        with directory(program.parent,private_from=root) as fd:
            verify_program(root,program)
            _rename(fd,program.name,retired.name,1)
            os.fsync(fd)
        try:
            verify_program(root,retired,expected_program=program)
            shutil.rmtree(retired)
        except (OSError,GFSError,ValueError) as exc:
            return f"Programa y accesos retirados. Quedó una copia de programa para revisión: {retired}. No se han borrado datos. Detalle: {exc}"
    return "GEOFRONT Folder Studio 1.0.0 desinstalado, incluidos sus menús.\nSe conservan GFS-PRUEBA, biblioteca, favoritos, configuración, historial, respaldos, runtime opcional y versiones anteriores."

@managed
def menu_install():
    root,program,_=paths()
    verify_program(root,program)
    path=service_path();wanted=service_text(program)
    with entry_dir(path.parent,create=True) as fd:
        if verify_entry(fd,path.name,wanted):
            if not os.stat(path.name,dir_fd=fd,follow_symlinks=False).st_mode&0o100:
                repair_permission(fd,path.name,wanted)
            return "El menú contextual de GEOFRONT 1.0.0 ya está instalado."
        publish_entry(fd,path.name,wanted,0o700)
    return "Menú contextual instalado. Reabre Dolphin si no aparece."

@managed
def menu_uninstall():
    root,program,_=paths()
    path=service_path()
    verify_program(root,program)
    try:
        with entry_dir(path.parent) as fd:
            remove_entry(fd,path.name,service_text(program))
    except FileNotFoundError:
        pass
    return "Menú contextual retirado. Programa y datos conservados."

def repair_permission(fd,name,wanted):
    if not verify_entry(fd,name,wanted):
        raise GFSError("El acceso ya no existe.")
    r=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=fd)
    try:
        st=validate_regular(r,name,scope="de acceso gestionado")
        current=os.stat(name,dir_fd=fd,follow_symlinks=False)
        if (not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or st.st_nlink!=1
            or st.st_mode&0o022 or _identity(current)!=_identity(st)
            or _read_all(r,65536)!=wanted or os.fstat(r).st_ctime_ns!=st.st_ctime_ns):
            raise GFSError("El acceso cambió; no se repara.")
        os.fchmod(r,0o700);os.fsync(r);os.fsync(fd)
    finally:
        os.close(r)

@managed
def repair_access():
    root,program,desktop=paths()
    verify_program(root,program)
    service=service_path()
    with entry_dir(desktop.parent,create=True) as df,entry_dir(service.parent,create=True) as sf:
        # Validar AMBOS antes de publicar ninguno. No se reemplaza una entrada ajena.
        entries=[(df,desktop,desktop_text(program),0o644),(sf,service,service_text(program),0o700)]
        present=[verify_entry(fd,path.name,wanted) for fd,path,wanted,mode in entries]
        for (fd,path,wanted,mode),exists in zip(entries,present):
            if not exists:
                publish_entry(fd,path.name,wanted,mode)
            elif path==service and not os.stat(path.name,dir_fd=fd,follow_symlinks=False).st_mode&0o100:
                repair_permission(fd,path.name,wanted)
    return "Accesos KDE y Dolphin comprobados y reparados. Tus datos no se han modificado."

def main(argv=None):
    initialize()
    parser=argparse.ArgumentParser(description=tr('Instalación privada GEOFRONT'))
    parser.add_argument("action",choices=("install","uninstall","menu-install","menu-uninstall","repair-access"))
    args=parser.parse_args(argv)
    try:
        if os.geteuid()==0:
            raise GFSError("No ejecutar con sudo/root.")
        result={"install":install,"uninstall":uninstall,"menu-install":menu_install,"menu-uninstall":menu_uninstall,"repair-access":repair_access}[args.action]()
        print(detail(result))
        return 0
    except (GFSError,OSError,ValueError,TypeError) as exc:
        print(tr('Operación rechazada: {0}', detail(exc)),file=sys.stderr)
        return 1

if __name__=="__main__":
    raise SystemExit(main())
