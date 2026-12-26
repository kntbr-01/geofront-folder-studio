"""Biblioteca/configuración XDG y archivo de journal; .directory solo en LabBackend."""
from __future__ import annotations
import contextlib
import fcntl
import hashlib
import json
import os
import re
import stat
import uuid
import unicodedata
from dataclasses import asdict
from pathlib import Path

from .backend import GFSError, DIR_FLAGS, MAX_JOURNAL, _read_all, _write_all, _owned_dir, _same_mount, _identity
from .designs import Design, color_value
from .icons import IconAsset, design_asset, normalize, put, ICONS, MAX_STORE_ITEM
from .raster import IconError
from .xdg import APP, base, directory
from .xdg_permissions import validate_directory, validate_regular

RESOURCE=re.compile(r"[a-f0-9]{64}\.(svg|png)\Z")
DIGEST=re.compile(r"[a-f0-9]{64}\Z")
LIMIT=64*1024
COLLECTION="collection-0.3.json"
COLLECTION_LIMIT=512*1024
MAX_SAVED=512
CATALOG_KEY=re.compile(r"[a-f0-9]{64}-(design|icon)\.json\Z")
NAMED_KEY=re.compile(r"named-[a-f0-9]{32}\Z")

def preset_name(name):
    if not isinstance(name,str):
        raise GFSError("Nombre de diseño inválido.")
    name=unicodedata.normalize("NFC",name).strip()
    if not 1<=len(name)<=80 or any(unicodedata.category(c).startswith("C") for c in name):
        raise GFSError("Usa un nombre de 1 a 80 caracteres, sin controles.")
    return name

def _collection_default():
    return {"schema":1,"named":{},"favorites":[]}

def _validate_collection(value):
    """Metadatos aparte del catálogo histórico; fallo cerrado ante corrupción."""
    try:
        if (not isinstance(value,dict) or set(value)!={"schema","named","favorites"}
                or type(value["schema"]) is not int or value["schema"]!=1
                or not isinstance(value["named"],dict) or not isinstance(value["favorites"],list)
                or len(value["named"])>MAX_SAVED or len(value["favorites"])>MAX_SAVED):
            raise ValueError("esquema")
        seen=set()
        for key,entry in value["named"].items():
            if (not NAMED_KEY.fullmatch(key) or not isinstance(entry,dict)
                    or set(entry)!={"name","catalog"} or not isinstance(entry["catalog"],str)
                    or not CATALOG_KEY.fullmatch(entry["catalog"])):
                raise ValueError("referencia")
            name=preset_name(entry["name"])
            if name!=entry["name"] or name.casefold() in seen:
                raise ValueError("nombre")
            seen.add(name.casefold())
        favs=value["favorites"]
        if (any(not isinstance(k,str) or not (CATALOG_KEY.fullmatch(k) or k in value["named"]) for k in favs)
                or len(set(favs))!=len(favs)):
            raise ValueError("favoritos")
    except (ValueError,TypeError,KeyError,AttributeError,GFSError) as exc:
        raise GFSError("Colección de diseños/favoritos inválida; no se sobrescribe.") from exc
    return value


def read_file(fd,name,limit):
    st=os.stat(name,dir_fd=fd,follow_symlinks=False)
    if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_uid!=os.geteuid() or st.st_mode&0o077 or st.st_size>limit:
        raise GFSError("Archivo persistente inseguro o demasiado grande.")
    r=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=fd)
    try:
        initial=validate_regular(r,name,private=True,scope="persistente")
        _same_mount(fd,r)
        raw=_read_all(r,limit)
        final=os.stat(name,dir_fd=fd,follow_symlinks=False)
        end=os.fstat(r)
        if _identity(initial)!=_identity(st) or _identity(final)!=_identity(end) or initial.st_ctime_ns!=end.st_ctime_ns or end.st_ctime_ns!=final.st_ctime_ns:
            raise GFSError("Archivo persistente cambió durante lectura.")
        return raw
    finally:
        os.close(r)

def atomic(fd,name,raw,*,immutable=False):
    """No seguir enlaces, no sobrescribir un respaldo por huella."""
    try:
        old=read_file(fd,name,max(len(raw),MAX_JOURNAL))
    except FileNotFoundError:
        old=None
    if old==raw:
        return
    if old is not None and immutable:
        raise GFSError("Recurso persistente alterado: no se sobrescribe.")
    temp=".gfs-"+uuid.uuid4().hex+".tmp"
    w=os.open(temp,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW|os.O_CLOEXEC,0o600,dir_fd=fd)
    try:
        try:
            _write_all(w,raw); os.fsync(w)
        finally:
            os.close(w)
        if immutable:
            try:
                os.link(temp,name,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
            except FileExistsError:
                if read_file(fd,name,max(len(raw),MAX_JOURNAL))!=raw:
                    raise GFSError("Recurso persistente en conflicto.")
        else:
            os.replace(temp,name,src_dir_fd=fd,dst_dir_fd=fd)
        os.fsync(fd)
    finally:
        try:
            os.unlink(temp,dir_fd=fd)
        except FileNotFoundError:
            pass

def encode(value):
    return json.dumps(value,ensure_ascii=True,sort_keys=True,indent=2).encode()+b"\n"

class Profile:
    def __init__(self):
        self.data=base("data")/APP
        self.config=base("config")/APP
        self.state=base("state")/APP

    def settings(self):
        try:
            with directory(self.config,private_from=self.config) as fd:
                raw=read_file(fd,"settings.json",LIMIT)
        except FileNotFoundError:
            return Design(),True
        try:
            payload=json.loads(raw)
            if payload["schema"]!=1 or type(payload["refresh"]) is not bool:
                raise ValueError("Configuración incompatible")
            design=Design(**payload["design"])
            design_asset(design)
            return design,payload["refresh"]
        except (ValueError,KeyError,TypeError) as exc:
            raise GFSError("Configuración inválida; no se sobrescribirá.") from exc

    def save_settings(self,design,refresh):
        # No machacar una configuración preexistente ilegible.
        self.settings()
        design_asset(design)
        with directory(self.config,create=True,private_from=self.config) as fd:
            atomic(fd,"settings.json",encode({"schema":1,"design":asdict(design),"refresh":bool(refresh)}))

    def remember(self,asset,name,design=None):
        safe=normalize(asset.data,asset.extension)
        if safe!=asset:
            raise GFSError("Activo no normalizado.")
        if design is not None and design_asset(design)!=asset:
            raise GFSError("El diseño no coincide con el activo.")
        name=str(name)[:160]
        with directory(self.data,create=True,private_from=self.data) as fd:
            put(fd,ICONS,asset.data,asset.extension)
        with directory(self.data/"catalog",create=True,private_from=self.data) as fd:
            # Una entrada por tipo y huella. No perder etiqueta de una importación
            # al sincronizar iconos antiguos ya catalogados.
            fname=asset.digest+("-design.json" if design is not None else "-icon.json")
            try:
                item=json.loads(read_file(fd,fname,LIMIT))
                if item.get("file")!=asset.filename:
                    raise GFSError("Entrada de biblioteca alterada.")
                return
            except FileNotFoundError:
                pass
            except (ValueError,AttributeError) as exc:
                raise GFSError("Entrada de biblioteca ilegible.") from exc
            atomic(fd,fname,encode({"schema":1,"name":name,"file":asset.filename,
                                      "design":asdict(design) if design is not None else None}),immutable=True)

    def entries(self):
        result=[]
        try:
            with directory(self.data/"catalog",private_from=self.data) as fd:
                for name in sorted(os.listdir(fd)):
                    if not re.fullmatch(r"[a-f0-9]{64}-(design|icon)\.json",name):
                        continue
                    item=json.loads(read_file(fd,name,LIMIT))
                    if (not isinstance(item,dict) or item.get("schema")!=1 or not isinstance(item.get("name"),str)
                        or not isinstance(item.get("file"),str) or not RESOURCE.fullmatch(item["file"])
                        or not item["file"].startswith(name[:64])):
                        raise GFSError("Entrada de biblioteca no válida.")
                    result.append((name,item))
        except FileNotFoundError:
            return []
        except (ValueError,TypeError) as exc:
            raise GFSError("Biblioteca ilegible.") from exc
        return result

    def load(self,key):
        item=next((v for k,v in self.entries() if k==key),None)
        if item is None:
            raise GFSError("Entrada no disponible.")
        filename=item["file"]
        with directory(self.data/ICONS,private_from=self.data) as fd:
            raw=read_file(fd,filename,MAX_STORE_ITEM)
        asset=normalize(raw,filename.rsplit(".",1)[-1])
        if asset.filename!=filename or asset.data!=raw:
            raise GFSError("Huella del recurso no coincide; no se utiliza.")
        try:
            design=Design(**item["design"]) if item["design"] is not None else None
            if design is not None and design_asset(design)!=asset:
                raise GFSError("Diseño guardado no coincide.")
        except (TypeError,KeyError,ValueError) as exc:
            raise GFSError("Diseño guardado inválido.") from exc
        return asset,item["name"],design

    def _read_collection(self,fd):
        try:
            raw=read_file(fd,COLLECTION,COLLECTION_LIMIT)
        except FileNotFoundError:
            return _collection_default()
        try:
            return _validate_collection(json.loads(raw))
        except (ValueError,UnicodeError) as exc:
            raise GFSError("Colección de diseños/favoritos ilegible; no se sobrescribe.") from exc

    def _collection(self):
        try:
            with directory(self.config,private_from=self.config) as fd:
                return self._read_collection(fd)
        except FileNotFoundError:
            return _collection_default()

    @contextlib.contextmanager
    def _edit_collection(self):
        # Varias ventanas/contextos Dolphin pueden guardar a la vez. Un único
        # bloqueo por usuario y lectura dentro del bloqueo evita perder entradas.
        with directory(self.config,create=True,private_from=self.config) as fd:
            lock=os.open("collection-0.3.lock",os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,0o600,dir_fd=fd)
            try:
                st=os.fstat(lock)
                if (not stat.S_ISREG(st.st_mode) or st.st_uid!=os.geteuid()
                        or st.st_nlink!=1 or st.st_mode&0o077):
                    raise GFSError("Bloqueo de colección inseguro.")
                validate_regular(lock,"collection-0.3.lock",private=True,scope="persistente")
                _same_mount(fd,lock)
                fcntl.flock(lock,fcntl.LOCK_EX)
                previous=self._read_collection(fd)
                # No guardar si el directorio, lock o contenido cambian fuera
                # de este bloqueo cooperativo.
                fingerprint=encode(previous)
                yield previous
                validate_regular(lock,"collection-0.3.lock",private=True,scope="persistente")
                with directory(self.config,private_from=self.config) as fresh:
                    if _identity(os.fstat(fresh))!=_identity(os.fstat(fd)):
                        raise GFSError("Configuración desplazada.")
                    current=os.stat("collection-0.3.lock",dir_fd=fresh,follow_symlinks=False)
                    if _identity(current)!=_identity(st) or not stat.S_ISREG(current.st_mode):
                        raise GFSError("Bloqueo de colección sustituido.")
                    if encode(self._read_collection(fd))!=fingerprint:
                        raise GFSError("Colección modificada fuera de la operación; no se sobrescribe.")
                    _validate_collection(previous)
                    self._library_rows(previous)
                    raw=encode(previous)
                    if len(raw)>COLLECTION_LIMIT:
                        raise GFSError("Límite de colección alcanzado.")
                    atomic(fd,COLLECTION,raw)
            finally:
                os.close(lock)

    def _library_rows(self,collection):
        catalog=dict(self.entries())
        rows={key:{**item,"named":False,"catalog":key,"favorite":False} for key,item in catalog.items()}
        for key,item in collection["named"].items():
            original=catalog.get(item["catalog"])
            if original is None:
                raise GFSError("Diseño guardado sin recurso de catálogo. Se conserva la colección.")
            rows[key]={**original,"name":item["name"],"named":True,"catalog":item["catalog"],"favorite":False}
        for key in collection["favorites"]:
            if key not in rows:
                raise GFSError("Favorito sin recurso de catálogo. Se conserva la colección.")
            rows[key]["favorite"]=True
        return sorted(rows.items(),key=lambda row:(not row[1]["favorite"],row[1]["name"].casefold(),row[0]))

    def library_entries(self,*,favorites_only=False):
        rows=self._library_rows(self._collection())
        return [(k,v) for k,v in rows if not favorites_only or v["favorite"]]

    def save_named(self,asset,name,design=None):
        name=preset_name(name)
        with self._edit_collection() as collection:
            self._library_rows(collection)
            if any(row["name"].casefold()==name.casefold() for row in collection["named"].values()):
                raise GFSError("Ya existe un diseño con ese nombre. No se sobrescribe; elige otro.")
            if len(collection["named"])>=MAX_SAVED:
                raise GFSError("Límite de diseños guardados alcanzado.")
            self.remember(asset,name,design)
            catalog=asset.digest+("-design.json" if design is not None else "-icon.json")
            actual,_,saved_design=self.load(catalog)
            if actual!=asset or (saved_design is None)!=(design is None):
                raise GFSError("Recurso de catálogo incompatible.")
            key="named-"+uuid.uuid4().hex
            collection["named"][key]={"name":name,"catalog":catalog}
        return key

    def set_favorite(self,key,favorite):
        if type(favorite) is not bool:
            raise GFSError("Estado de favorito inválido.")
        with self._edit_collection() as collection:
            row=dict(self._library_rows(collection)).get(key)
            if row is None:
                raise GFSError("Recurso no disponible.")
            # Validar también el recurso antes de marcar. Quitar favorito
            # no elimina el recurso ni modifica el catálogo.
            if favorite:
                self.load(row["catalog"])
                if key not in collection["favorites"]:
                    if len(collection["favorites"])>=MAX_SAVED:
                        raise GFSError("Límite de favoritos alcanzado.")
                    collection["favorites"].append(key)
            else:
                collection["favorites"]=[k for k in collection["favorites"] if k!=key]

    def load_library(self,key):
        row=dict(self.library_entries()).get(key)
        if row is None:
            raise GFSError("Recurso no disponible.")
        asset,_,design=self.load(row["catalog"])
        return asset,row["name"],design

    def sync(self,engine):
        """Replica el estado validado bajo bloqueo; jamás lo migra ni sustituye."""
        warnings=[]
        with engine._root() as root_fd, engine._journal(root_fd,create=False) as journal:
            if journal is None or not journal.data["operations"]:
                return warnings
            raw=encode(journal.data)
            labkey=hashlib.sha256(encode([str(engine.root),journal.root_stable])).hexdigest()[:32]
            path=self.state/"labs"/labkey
            with directory(path,create=True,private_from=self.state) as fd:
                # Copia inmutable por versión real del journal; conserva anteriores.
                atomic(fd,"journal-"+hashlib.sha256(raw).hexdigest()+".json",raw,immutable=True)
                rows=[{k:op[k] for k in ("id","relative","kind","phase","time","batch")} for op in journal.data["operations"]]
                atomic(fd,"history.json",encode({"lab":str(engine.root),"operations":rows}))
            try:
                source=os.open(ICONS,DIR_FLAGS,dir_fd=journal.fd)
            except FileNotFoundError:
                return warnings
            try:
                st=_owned_dir(source,writable=False); _same_mount(journal.fd,source)
                if st.st_mode&0o077:
                    raise GFSError("Almacén de laboratorio no privado.")
                validate_directory(source,engine.root/ICONS,private=True,scope="del almacén")
                for filename in sorted(os.listdir(source)):
                    if not RESOURCE.fullmatch(filename):
                        continue
                    try:
                        old=read_file(source,filename,MAX_STORE_ITEM)
                        if hashlib.sha256(old).hexdigest()!=filename[:64]:
                            raise GFSError("Huella del recurso anterior no coincide.")
                        asset=normalize(old,filename.rsplit(".",1)[-1])
                        if asset.data!=old:
                            raise GFSError("Recurso antiguo no canónico.")
                        # Si existe un diseño catalogado, no duplicarlo como importación.
                        with directory(self.data/"catalog",create=True,private_from=self.data) as fd:
                            try:
                                os.stat(asset.digest+"-design.json",dir_fd=fd,follow_symlinks=False)
                                continue
                            except FileNotFoundError:
                                pass
                        self.remember(asset,"Recurso anterior · "+asset.digest[:12])
                    except (GFSError,OSError,IconError,ValueError) as exc:
                        warnings.append(f"Recurso {filename[:12]}: {exc}")
            finally:
                os.close(source)
        return warnings
