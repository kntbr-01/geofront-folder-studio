"""Modo Beta restringido: carpetas propias con o sin contenido, HOME local, journal y activos XDG separados.

El modo de laboratorio se conserva. Ningún destino se busca por inodo
ni se sigue automáticamente después de un traslado.
"""
from __future__ import annotations

import contextlib
import ctypes
import fcntl
import hashlib
import json
import os
import re
import stat
import time
import unicodedata
import uuid
from pathlib import Path

from . import backend as b
from .backend import GFSError, Conflict, Pending, Journal, DIR_FLAGS, MAX_JOURNAL, MAX_OPERATIONS, DOT
from .desktop_entry import parse, set_icon
from .icons import IconAsset, ICONS, normalize, import_file, put, _check_existing
from .profile import atomic, encode, read_file
from .xdg_permissions import validate_directory, validate_regular
from .xdg import APP, base, from_home

BATCH_MAX=32
LOCAL_FS={"ext2","ext3","ext4","btrfs","xfs","f2fs"}
BACKUP=re.compile(r"backup-([a-f0-9]{32})\.json\Z")
SCOPE="geofront-beta-v1"

def _mount_type(fd):
    mid=b._mount_id(fd)
    with open("/proc/self/mountinfo",encoding="utf-8",errors="surrogateescape") as f:
        for line in f:
            a,sep,z=line.partition(" - ")
            fields=a.split(); tail=z.split()
            if sep and fields and fields[0]==str(mid) and tail:
                return tail[0]
    raise GFSError("No se pudo identificar el sistema de archivos local.")

def _local(fd):
    fs=_mount_type(fd)
    if fs not in LOCAL_FS:
        raise GFSError(f"HOME no está en un sistema de archivos local persistente admitido ({fs}).")

def _folder(fd):
    st=os.fstat(fd)
    return {"identity":b._identity(st),"stable_id":b._stable(fd),"mode":stat.S_IMODE(st.st_mode),"uid":st.st_uid,"gid":st.st_gid,
            "atime_ns":st.st_atime_ns,"mtime_ns":st.st_mtime_ns,"ctime_ns":st.st_ctime_ns,
            "xattrs":{name:b._b64(os.getxattr(fd,name)) for name in sorted(os.listxattr(fd))}}

def _stable_folder(st):
    # Tiempos de directorio varían con las entradas .directory/temporales.
    return {k:v for k,v in st.items() if k not in ("atime_ns","mtime_ns","ctime_ns","identity")}

def _revision(dot,folder):
    # Los tiempos del DIRECTORIO cambian al añadir, borrar o renombrar
    # entradas normales. No son evidencia de cambios de icono. Sí se conserva
    # la identidad transitoria (por operación), persistente, permisos, dueño,
    # grupo, xattrs y la revisión estricta del archivo .directory.
    payload={"dot":b._revision(dot,folder["identity"]),
             "folder":{"identity":folder["identity"],**_stable_folder(folder)}}
    return hashlib.sha256(encode(payload)).hexdigest()

def _empty(fd, temp=None):
    """Solo para migración v1: no relajar la prueba histórica de Beta.1."""
    allowed={DOT}
    if temp is not None:
        allowed.add(temp)
    if any(name not in allowed for name in os.listdir(fd)):
        raise GFSError("La migración v1 exige el estado vacío histórico de Beta.")

def _guard_entries(fd, temp=None):
    """Inspeccionar exclusivamente nombres directos de temporales GFS.
    No abrir, leer, contar, validar ni recorrer archivos/subcarpetas normales.
    Un nombre reservado desconocido se conserva y bloquea la operación.
    """
    if temp is not None and not b.TEMP_RX.fullmatch(temp):
        raise Conflict("Nombre temporal no reconocido.")
    with os.scandir(fd) as entries:
        for entry in entries:
            if b.TEMP_RX.fullmatch(entry.name) and entry.name != temp:
                raise Conflict("Hay un temporal GEOFRONT no reconciliado. No se toca ningún archivo; revisa pendientes.")

def _rename(fd,src,dst,flags):
    # Linux renameat2: intercambio no destructivo o traslado exclusivo.
    # No recurrir a os.replace si FS/kernel no lo admite.
    libc=ctypes.CDLL(None,use_errno=True)
    func=getattr(libc,"renameat2",None)
    if func is None:
        raise GFSError("renameat2 no está disponible; no cambiar el archivo.")
    func.argtypes=[ctypes.c_int,ctypes.c_char_p,ctypes.c_int,ctypes.c_char_p,ctypes.c_uint]
    func.restype=ctypes.c_int
    if func(fd,os.fsencode(src),fd,os.fsencode(dst),flags)!=0:
        code=ctypes.get_errno()
        raise OSError(code,os.strerror(code))

def _backup_data(op):
    return encode({k:op[k] for k in ("id","relative","folder_id","kind","time","batch",
                                    "before","original","folder_before","temp","proposed")})

class BetaJournal(Journal):
    def __init__(self,fd,root,identity,verify,root_stable,*,legacy=False):
        self.verify=verify
        names=os.listdir(fd)
        has_journal=b.JOURNAL in names
        if not has_journal and any(BACKUP.fullmatch(n) or n=="anchor.json" for n in names):
            raise GFSError("Journal Beta ausente pero existen respaldos. No se recrea ni se modifica ningún destino.")
        super().__init__(fd,root,identity,root_stable,legacy=legacy)
        if not has_journal:
            self.data["scope"]=SCOPE
        self._verify_backups()
        self.fingerprint=self._fingerprint()
        # Detectar edición ajena incluso durante la carga del journal.
        if has_journal:
            try:
                current=json.loads(read_file(self.fd,b.JOURNAL,MAX_JOURNAL))
            except (ValueError,UnicodeError) as exc:
                raise Conflict("Journal Beta cambió durante lectura.") from exc
            if current!=self.data:
                raise Conflict("Journal Beta cambió durante lectura.")

    def _fingerprint(self):
        try:
            return hashlib.sha256(read_file(self.fd,b.JOURNAL,MAX_JOURNAL)).hexdigest()
        except FileNotFoundError:
            return None

    def _validate(self):
        super()._validate()
        if self.data.get("scope")!=SCOPE:
            raise GFSError("Journal no pertenece a la Beta.")
        try:
            for op in self.data["operations"]:
                if op["step"] not in ("Intent","Ready","Finished"):
                    raise ValueError("fase interna")
                if not op["temp"] or not b.TEMP_RX.fullmatch(op["temp"]):
                    raise ValueError("temporal")
                if op["relative"]=="." or any(x.startswith(".") or x=="GFS-PRUEBA" for x in Path(op["relative"]).parts):
                    raise ValueError("ruta")
                if op["folder_before"]["identity"]!=op["folder_id"]:
                    raise ValueError("identidad")
                for key in ("folder_before","folder_ready","folder_after"):
                    meta=op[key]
                    if meta is not None:
                        if (meta["identity"]!=op["folder_id"] if "folder_stable" not in op else meta["identity"][1]!=op["folder_id"][1] or meta.get("stable_id")!=op["folder_stable"]) or meta["uid"]!=os.geteuid() or not isinstance(meta["xattrs"],dict):
                            raise ValueError("metadatos")
                        for n in ("mode","uid","gid","atime_ns","mtime_ns","ctime_ns"):
                            if type(meta[n]) is not int:
                                raise ValueError("metadatos")
                        for val in meta["xattrs"].values():
                            b._unb64(val)
                if op["phase"] in ("Applied","Restored") and (op["step"]!="Finished" or op["folder_after"] is None):
                    raise ValueError("commit")
                if op["step"]=="Ready" and op["folder_ready"] is None:
                    raise ValueError("staging")
                op["proposed"]
        except (ValueError,TypeError,KeyError,AttributeError) as exc:
            raise GFSError("Journal Beta inválido: no se sobrescribe.") from exc

    def _verify_backups(self):
        valid=set()
        for op in self.data["operations"]:
            name="backup-"+op["id"]+".json"
            valid.add(name)
            try:
                raw=read_file(self.fd,name,MAX_JOURNAL)
            except FileNotFoundError:
                # Si el corte fue antes de guardar el respaldo, no hubo staging.
                if op["step"]=="Intent" or (op["phase"]=="Aborted" and op["folder_ready"] is None):
                    continue
                raise GFSError("Falta un respaldo Beta. No se modifica ningún destino.")
            if raw!=_backup_data(op):
                raise GFSError("Respaldo Beta alterado. No se modifica ningún destino.")
        if any(BACKUP.fullmatch(name) and name not in valid for name in os.listdir(self.fd)):
            raise GFSError("Respaldo sin registro en el journal. No se recrea el historial.")

    def verify_current(self):
        self.verify()
        if self._fingerprint()!=self.fingerprint:
            raise Conflict("Journal Beta cambió fuera de la operación. No se sobrescribe.")

    def save(self):
        self.verify_current()
        super().save()
        self.verify()
        self.fingerprint=self._fingerprint()

    def verify_backup(self,op):
        self.verify_current()
        if read_file(self.fd,"backup-"+op["id"]+".json",MAX_JOURNAL)!=_backup_data(op):
            raise Conflict("El respaldo original cambió antes de escribir.")

    def backup(self,op):
        self.verify()
        atomic(self.fd,"backup-"+op["id"]+".json",_backup_data(op),immutable=True)
        self.verify()

class BetaBackend:
    """Autorización de una carpeta por operación; no existe destino predeterminado."""
    def __init__(self):
        if os.geteuid()==0:
            raise GFSError("No ejecutar con sudo/root.")
        self.root=b._canonical_absolute(Path.home())
        self.bases={k:base(k) for k in ("data","state","config")}
        self.state=self.bases["state"]/APP/"beta"
        self.data=self.bases["data"]/APP/"beta"
        with self._root(writable=False):
            pass

    @contextlib.contextmanager
    def _root(self,*,writable=True):
        fd=b._open_dir_path(self.root)
        try:
            b._owned_dir(fd,writable=False)
            validate_directory(fd,self.root,scope="HOME de Beta")
            _local(fd)
            yield fd
        finally:
            os.close(fd)

    def relative(self,target):
        if target is None:
            raise GFSError("Beta: selecciona explícitamente una carpeta.")
        p=Path(target).expanduser()
        if ".." in p.parts:
            raise GFSError("No se permite '..'.")
        if not p.is_absolute():
            p=self.root/p
        if not p.is_relative_to(self.root) or p==self.root:
            raise GFSError("Beta: solo carpetas concretas del HOME, nunca HOME ni rutas externas.")
        rel=p.relative_to(self.root)
        if any(part.startswith(".") or part.casefold()=="gfs-prueba" or
               any(unicodedata.category(c).startswith("C") for c in part) for part in rel.parts):
            raise GFSError("Carpeta oculta, de laboratorio, reservada o nombre no admitido.")
        if any(p.is_relative_to(x) or x.is_relative_to(p) for x in self.bases.values()):
            raise GFSError("Ubicación de datos/configuración XDG reservada.")
        return str(rel)

    @contextlib.contextmanager
    def _target(self,root_fd,rel,*,writable=True):
        if self.relative(rel)!=rel:
            raise GFSError("Ruta Beta no canónica.")
        with from_home(root_fd,self.root,self.root/rel,scope="destino Beta") as fd:
            b._owned_dir(fd,writable=writable)
            yield fd

    @contextlib.contextmanager
    def _xdg(self,root_fd,path,*,create=False):
        # Exactamente la misma política XDG que el perfil y el instalador.
        # Los datos Beta dentro de APP siguen siendo estrictamente privados.
        with from_home(root_fd,self.root,path,create=create,
                       private_roots=tuple(x/APP for x in self.bases.values()),
                       sync_created=True) as fd:
            yield fd

    def _verify_location(self,root_fd,rel,fd):
        with self._root(writable=False) as fresh:
            if b._identity(os.fstat(fresh))!=b._identity(os.fstat(root_fd)):
                raise Conflict("HOME desplazado o sustituido.")
            with self._target(fresh,rel) as target:
                if b._identity(os.fstat(target))!=b._identity(os.fstat(fd)):
                    raise Conflict("Carpeta desplazada o sustituida.")

    @contextlib.contextmanager
    def _journal(self,root_fd,*,create=False,legacy=False):
        cm=self._xdg(root_fd,self.state,create=create)
        try:
            state_fd=cm.__enter__()
        except FileNotFoundError:
            if create:
                raise
            yield None
            return
        lock=None
        try:
            lock=os.open("lock",os.O_RDWR|os.O_CREAT|os.O_CLOEXEC|os.O_NOFOLLOW|os.O_NONBLOCK,0o600,dir_fd=state_fd)
            st=os.fstat(lock)
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid() or st.st_nlink!=1 or st.st_mode&0o077:
                raise GFSError("Bloqueo Beta inseguro.")
            validate_regular(lock,self.state/"lock",private=True,scope="del journal Beta")
            b._same_mount(state_fd,lock)
            try:
                fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise GFSError("Otra instancia Beta está trabajando; espera y vuelve a seleccionar.") from exc
            def verify():
                validate_regular(lock,self.state/"lock",private=True,scope="del journal Beta")
                with self._root(writable=False) as fresh:
                    if b._identity(os.fstat(fresh))!=b._identity(os.fstat(root_fd)):
                        raise Conflict("HOME cambió.")
                    with self._xdg(fresh,self.state) as check:
                        if b._identity(os.fstat(check))!=b._identity(os.fstat(state_fd)):
                            raise Conflict("Almacén de respaldos desplazado.")
                        current_lock=os.stat("lock",dir_fd=check,follow_symlinks=False)
                        if b._identity(current_lock)!=b._identity(os.fstat(lock)) or not stat.S_ISREG(current_lock.st_mode):
                            raise Conflict("Bloqueo Beta sustituido.")
            j=BetaJournal(state_fd,self.root,b._identity(os.fstat(root_fd)),verify,b._stable(root_fd),legacy=legacy)
            yield j
        finally:
            if lock is not None:
                os.close(lock)
            cm.__exit__(None,None,None)

    def children(self,relative):
        manager=self._root(writable=False)
        with manager as root_fd, (contextlib.nullcontext(root_fd) if relative=="." else self._target(root_fd,self.relative(relative),writable=False)) as fd:
            out=[]
            with os.scandir(fd) as entries:
                for entry in entries:
                    try:
                        if not entry.is_dir(follow_symlinks=False):
                            continue
                        rel=self.relative(Path(relative)/entry.name)
                        with self._target(root_fd,rel,writable=False):
                            out.append(rel)
                    except (GFSError,OSError,ValueError):
                        continue
            return sorted(out,key=str.casefold)

    def can_select(self,relative):
        try:
            # Seleccionar una carpeta no exige inspeccionar el contenido de
            # cada elemento que aparece en el árbol. La revisión de .directory
            # y de temporales se hace al añadir/confirmar el destino concreto.
            with self._root(writable=False) as root_fd,self._target(root_fd,self.relative(relative)) as fd:
                pass
            return True
        except (GFSError,OSError,ValueError):
            return False

    def _resolve(self,icon):
        if isinstance(icon,str) and b.THEME_RX.fullmatch(icon):
            raise GFSError("Beta aplica recursos validados de la biblioteca o importados, no nombres directos del tema.")
        asset=normalize(icon.data,icon.extension) if isinstance(icon,IconAsset) else import_file(icon)
        val=str(self.data/ICONS/asset.filename)
        if val!=val.strip() or any(c in val for c in "\r\n\x00\\$"):
            raise GFSError("Ruta del almacén no admitida por KConfig.")
        return val,asset

    def _verify_asset(self,root_fd,asset):
        if asset is not None:
            with self._xdg(root_fd,self.data/ICONS) as assets:
                if not _check_existing(assets,asset.filename,asset.data):
                    raise Conflict("Icono persistente desapareció.")

    def _current(self,fd,j,rel):
        folder=_folder(fd)
        active=None
        if j is not None:
            j.guard(rel,folder["stable_id"])
            active=j.active(rel)
        _guard_entries(fd)
        before=b._snapshot(fd)
        current=_folder(fd)
        if _revision(None,folder)!=_revision(None,current):
            raise Conflict("Identidad, permisos o atributos de carpeta cambiaron durante la inspección.")
        folder=current
        if active is not None:
            if not b._persistent_matches(before,j.bound_snapshot(active,"after"),strict=True) or _stable_folder(folder)!=_stable_folder({**active["folder_after"],"stable_id":j.folder_stable(active)}):
                raise Conflict("Cambios externos en .directory o metadatos de carpeta. Se conserva el estado actual.")
        elif before is not None:
            icon=parse(b._bytes(before)).icon
            if icon and "/"+APP+"/beta/icons/" in icon:
                raise Conflict("Icono gestionado por Beta sin registro activo. No se adopta como original; revisa XDG e historial.")
        return before,folder,active

    def inspect(self,target,icon=None):
        rel=self.relative(target);val=None if icon is None else self._resolve(icon)[0]
        with self._root(writable=False) as root_fd,self._target(root_fd,rel) as fd,self._journal(root_fd) as j:
            before,folder,active=self._current(fd,j,rel)
            old=parse(b._bytes(before)).icon
            proposed=set_icon(b._bytes(before),val) if val is not None else None
            return {"folder":str(self.root/rel),"relative":rel,"identity":folder["identity"],
                    "exists":before is not None,"icon":old,"proposed":val,
                    "would_change":proposed is not None and proposed!=b._bytes(before),
                    "revision":_revision(before,folder),
                    "original_icon":parse(b._bytes(active["original"])).icon if active else None,
                    "original_exists":active is not None and active["original"] is not None,
                    "has_history":active is not None}

    def apply(self,target,icon,*,expected_revision=None,expected_icon=None,batch=None):
        if expected_revision is None or expected_icon is None:
            raise GFSError("Beta requiere inspección y confirmación de revisión.")
        rel=self.relative(target);val,asset=self._resolve(icon)
        if val!=expected_icon:
            raise Conflict("El icono cambió desde la inspección.")
        with self._root() as root_fd,self._target(root_fd,rel) as fd,self._journal(root_fd,create=True) as j:
            before,folder,active=self._current(fd,j,rel)
            if _revision(before,folder)!=expected_revision:
                raise Conflict("Identidad, permisos, atributos o .directory cambiaron desde la confirmación.")
            data=set_icon(b._bytes(before),val)
            if data==b._bytes(before):
                self._verify_asset(root_fd,asset)
                return {"status":"Sin cambios","folder":str(self.root/rel)}
            if asset is not None:
                with self._xdg(root_fd,self.data,create=True) as af:
                    if put(af,ICONS,asset.data,asset.extension)!=asset.filename:
                        raise Conflict("Huella del recurso inesperada.")
                self._verify_asset(root_fd,asset)
            original=active["original"] if active else before
            return self._commit(root_fd,fd,j,rel,"apply",before,folder,original,data,before,val,asset,batch)

    def restore(self,target,*,expected_revision=None,batch=None):
        if expected_revision is None:
            raise GFSError("Beta requiere inspección y confirmación de revisión.")
        rel=self.relative(target)
        with self._root() as root_fd,self._target(root_fd,rel) as fd,self._journal(root_fd) as j:
            before,folder,active=self._current(fd,j,rel)
            if _revision(before,folder)!=expected_revision:
                raise Conflict("Identidad, permisos, atributos o .directory cambiaron desde la confirmación.")
            if not active:
                return {"status":"Sin historial","folder":str(self.root/rel)}
            original=active["original"]
            return self._commit(root_fd,fd,j,rel,"restore",before,folder,original,b._bytes(original),original,
                                parse(b._bytes(original)).icon,None,batch)

    def _commit(self,root_fd,fd,j,rel,kind,before,folder,original,data,metadata,val,asset,batch):
        if len(j.data["operations"])>=MAX_OPERATIONS:
            raise GFSError("Journal Beta lleno. No se elimina historial automáticamente.")
        oid=uuid.uuid4().hex;temp=f".gfs-{oid}.tmp"
        op={"id":oid,"batch":batch or oid,"relative":rel,"folder_id":folder["identity"],"folder_stable":folder["stable_id"],"kind":kind,
            "phase":"Pending","step":"Intent","time":time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime()),
            "before":before,"after":None,"original":original,"temp":temp,"folder_before":folder,
            "folder_ready":None,"folder_after":None,"proposed":val}
        j.data["operations"].append(op)
        try:
            # La copia y el intento persistente preceden incluso a los temporales del destino.
            j.save();j.backup(op);j.verify_backup(op)
            self._verify_location(root_fd,rel,fd);_guard_entries(fd)
            if _revision(b._snapshot(fd),_folder(fd))!=_revision(before,folder):
                raise Conflict("Destino cambió antes de preparar la escritura.")
            if data is not None:
                op["after"]=b._stage(fd,temp,data,metadata,restore_times=(kind=="restore"))
                os.fsync(fd)
            ready=_folder(fd)
            if _revision(None,ready)!=_revision(None,folder):
                raise Conflict("Identidad, permisos o atributos de carpeta cambiaron durante la preparación.")
            op["folder_ready"]=ready;op["step"]="Ready";j.save()
            self._verify_location(root_fd,rel,fd);j.verify_backup(op);self._verify_asset(root_fd,asset)
            _guard_entries(fd,temp if data is not None else None)
            if not b._matches(before,b._snapshot(fd),strict=True) or _revision(None,_folder(fd))!=_revision(None,op["folder_ready"]):
                raise Conflict("Cambio detectado justo antes de escribir.")
            if data is not None and not b._matches(op["after"],b._snapshot(fd,temp),strict=True):
                raise Conflict("Temporal alterado.")
            if before is None:
                os.link(temp,DOT,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
                # Reutilizar la prueba de enlace propio: nunca desvincular
                # una entrada ajena que haya ocupado el nombre temporal.
                b.LabBackend._recover_link(fd,op)
            elif data is None:
                # Traslado NOREPLACE del archivo que vamos a retirar: conserva
                # los bytes incluso ante una carrera de un editor externo.
                _rename(fd,DOT,temp,1)
            else:
                # RENAME_EXCHANGE conserva el archivo desplazado hasta verificarlo.
                _rename(fd,temp,DOT,2)
            os.fsync(fd)
            final=b._snapshot(fd)
            if not b._matches(final,op["after"]):
                raise Conflict("Verificación posterior distinta; se conservan ambos estados.")
            if before is not None:
                displaced=b._snapshot(fd,temp)
                if not b._matches(displaced,before):
                    raise Conflict("Archivo desplazado distinto del confirmado; se conserva el temporal, no se fuerza restauración.")
                b._remove_own_temp(fd,temp,displaced)
            _guard_entries(fd);os.fsync(fd)
            self._verify_location(root_fd,rel,fd)
            if not b._matches(final,b._snapshot(fd),strict=True):
                raise Conflict("Destino cambió después de la escritura.")
            final_folder=_folder(fd)
            if _revision(None,final_folder)!=_revision(None,folder):
                raise Conflict("Identidad, permisos o atributos de carpeta cambiaron después de la escritura.")
            op["after"]=final;op["folder_after"]=final_folder;op["step"]="Finished"
            op["phase"]="Applied" if kind=="apply" else "Restored";j.save()
        except Exception as exc:
            raise Pending(f"Operación Beta no confirmada ({oid[:8]}): {exc}. No se fuerza ningún cambio; revisa pendientes.") from exc
        return {"status":"Aplicado" if kind=="apply" else "Restaurado","folder":str(self.root/rel),"operation":oid}

    def history(self):
        with self._root(writable=False) as root_fd,self._journal(root_fd) as j:
            if j is None:
                return []
            result=[]
            for op in j.data["operations"]:
                row={k:op[k] for k in ("id","relative","kind","phase","time","batch")}
                row["scope"]="Beta";row["folder"]=str(self.root/op["relative"])
                # Solo comprobar ubicación; nunca buscarla en otras rutas.
                try:
                    with self._target(root_fd,op["relative"],writable=False) as fd:
                        if b._stable(fd)!=j.folder_stable(op):
                            raise Conflict("Identidad distinta")
                    row["location"]="En ruta"
                except (GFSError,OSError,ValueError):
                    row["location"]="Ausente, movida o no verificable"
                result.append(row)
            return result

    def recover(self):
        """Reconciliar pruebas verificables; no reescribir .directory."""
        result=[]
        with self._root() as root_fd,self._journal(root_fd) as j:
            if j is None:
                return []
            for op in j.data["operations"]:
                if op["phase"] not in ("Pending","Conflict"):
                    continue
                rel=op["relative"];temp=op["temp"]
                try:
                    with self._target(root_fd,rel) as fd:
                        if _stable_folder(_folder(fd))!=_stable_folder(op["folder_before"]):
                            raise Conflict("Identidad o metadatos de carpeta cambiaron.")
                        _guard_entries(fd,temp)
                        self._verify_location(root_fd,rel,fd);j.verify_current()
                        if op["step"]=="Intent":
                            # Consultar solo el nombre de la transacción, sin
                            # inspeccionar otros archivos.
                            try:
                                os.stat(temp,dir_fd=fd,follow_symlinks=False)
                            except FileNotFoundError:
                                pass
                            else:
                                raise Conflict("Intento sin preparación confirmada; se conserva el temporal.")
                            if not b._persistent_matches(b._snapshot(fd),op["before"],strict=True):
                                raise Conflict("Intento sin preparación confirmada; se conserva el estado.")
                            phase="Aborted"
                        elif op["step"]=="Ready":
                            j.verify_backup(op)
                            # Creación interrumpida entre link/unlink: limpiar
                            # exclusivamente el enlace propio conocido.
                            b.LabBackend._recover_link(fd,op)
                            now=b._snapshot(fd)
                            displaced=b._snapshot(fd,temp)
                            if b._persistent_matches(now,op["after"]):
                                if displaced is not None:
                                    if not b._persistent_matches(displaced,op["before"]):
                                        raise Conflict("Temporal no coincide con archivo previo; se conserva.")
                                    b._remove_own_temp(fd,temp,displaced)
                                phase="Restored" if op["kind"]=="restore" else "Applied"
                                op["after"]=now
                            elif b._persistent_matches(now,op["before"],strict=True):
                                if displaced is not None:
                                    if not b._persistent_matches(displaced,op["after"]):
                                        raise Conflict("Temporal no coincide con recurso preparado; se conserva.")
                                    b._remove_own_temp(fd,temp,displaced)
                                phase="Aborted"
                            else:
                                raise Conflict("Estado distinto del original y del previsto; no se reescribe .directory.")
                        else:
                            raise Conflict("Fase de recuperación no verificable.")
                        _guard_entries(fd);os.fsync(fd)
                        self._verify_location(root_fd,rel,fd)
                        final_folder=_folder(fd)
                        if _stable_folder(final_folder)!=_stable_folder(op["folder_before"]):
                            raise Conflict("Identidad, permisos o atributos de carpeta cambiaron durante la recuperación.")
                        op["folder_after"]=final_folder;op["step"]="Finished";op["phase"]=phase
                        result.append({"folder":str(self.root/rel),"status":phase})
                except (GFSError,OSError,ValueError) as exc:
                    op["phase"]="Conflict"
                    result.append({"folder":str(self.root/rel),"status":"Conflict","error":str(exc)})
                j.save()
        return result
