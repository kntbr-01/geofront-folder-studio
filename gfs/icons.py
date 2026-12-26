"""Importación, activos inmutables y almacenamiento local del laboratorio."""
from __future__ import annotations
from dataclasses import dataclass
import base64
import hashlib
import html
import os
from pathlib import Path
import stat
import uuid
from .raster import IconError, MAX_INPUT, normalize_png, normalize_ico
from .svg import normalize_svg
from .designs import Design, SHAPES, SYMBOLS, PALETTE

ICONS = "icons"
PREVIEWS = "previews"
MAX_STORE_ITEM = 12 * 1024 * 1024

@dataclass(frozen=True)
class IconAsset:
    data: bytes
    extension: str
    width: int
    height: int

    @property
    def digest(self) -> str:
        return hashlib.sha256(self.data).hexdigest()

    @property
    def filename(self) -> str:
        return self.digest + "." + self.extension

    @property
    def mime(self) -> str:
        return "image/svg+xml" if self.extension=="svg" else "image/png"

    def info(self) -> dict:
        return {"sha256":self.digest,"format":self.extension.upper(),
                "width":self.width,"height":self.height,"bytes":len(self.data)}


def normalize(data: bytes, suffix: str) -> IconAsset:
    suffix=suffix.lower().lstrip(".")
    if suffix=="svg":
        out,w,h=normalize_svg(data)
        return IconAsset(out,"svg",w,h)
    if suffix=="png":
        out,w,h=normalize_png(data)
        return IconAsset(out,"png",w,h)
    if suffix=="ico":
        out,w,h=normalize_ico(data)
        # Re-normalización garantiza que la copia es indistinguible de importar el PNG.
        out,w,h=normalize_png(out)
        return IconAsset(out,"png",w,h)
    raise IconError("Formato no admitido: SVG, PNG o ICO.")


def design_asset(design: Design) -> IconAsset:
    return normalize(design.svg(),"svg")


def _safe_read(path: Path) -> bytes:
    # Compartir exactamente la apertura segura por descriptores de 0.0.2.
    from .backend import _canonical_absolute, _open_dir_path, _identity, _read_all
    p=_canonical_absolute(path)
    parent=_open_dir_path(p.parent)
    fd=None
    try:
        st=os.stat(p.name,dir_fd=parent,follow_symlinks=False)
        if not stat.S_ISREG(st.st_mode) or not 1<=st.st_size<=MAX_INPUT:
            raise IconError("Fuente no ordinaria, vacía o superior a 10 MiB.")
        flags=os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC
        if st.st_uid==os.geteuid(): flags|=os.O_NOATIME
        fd=os.open(p.name,flags,dir_fd=parent)
        initial=os.fstat(fd)
        if _identity(initial)!=_identity(st) or not stat.S_ISREG(initial.st_mode):
            raise IconError("La fuente cambió al abrir.")
        data=_read_all(fd,MAX_INPUT)
        end=os.fstat(fd)
        final=os.stat(p.name,dir_fd=parent,follow_symlinks=False)
        if (_identity(end)!=_identity(final) or initial.st_size!=len(data)
                or initial.st_ctime_ns!=end.st_ctime_ns or end.st_ctime_ns!=final.st_ctime_ns):
            raise IconError("La fuente cambió mientras se leía.")
        return data
    finally:
        if fd is not None: os.close(fd)
        os.close(parent)


def import_file(path: str | Path) -> IconAsset:
    p=Path(path).expanduser()
    if not p.is_absolute() or ".." in p.parts:
        raise IconError("Usa una ruta absoluta sin '..'.")
    if p.suffix.lower() not in {".svg",".png",".ico"}:
        raise IconError("Extensión no admitida. Solo SVG, PNG e ICO.")
    return normalize(_safe_read(p),p.suffix)


def _private_directory(state_fd: int, kind: str) -> int:
    from .backend import DIR_FLAGS, _owned_dir, _same_mount, GFSError
    from .xdg_permissions import validate_directory
    if kind not in {ICONS,PREVIEWS}:
        raise IconError("Directorio interno desconocido.")
    try:
        os.mkdir(kind,0o700,dir_fd=state_fd)
        os.fsync(state_fd)
    except FileExistsError:
        pass
    fd=os.open(kind,DIR_FLAGS,dir_fd=state_fd)
    try:
        st=_owned_dir(fd)
        _same_mount(state_fd,fd)
        if stat.S_IMODE(st.st_mode)&0o077:
            raise IconError("Almacén no privado.")
        try:
            validate_directory(fd,kind,private=True,scope="del almacén")
        except GFSError as exc:
            raise IconError(str(exc)) from exc
        return fd
    except BaseException:
        os.close(fd)
        raise


def _check_existing(fd: int, name: str, data: bytes) -> bool:
    from .backend import _read_all, _identity, _same_mount, GFSError
    from .xdg_permissions import validate_regular
    try:
        st=os.stat(name,dir_fd=fd,follow_symlinks=False)
    except FileNotFoundError:
        return False
    if (not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or st.st_uid!=os.geteuid()
            or stat.S_IMODE(st.st_mode)&0o077 or st.st_size!=len(data)):
        raise IconError("Recurso del almacén inseguro o alterado. No se sobrescribe.")
    r=os.open(name,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK|os.O_CLOEXEC,dir_fd=fd)
    try:
        try:
            initial=validate_regular(r,name,private=True,scope="del almacén")
            _same_mount(fd,r)
        except GFSError as exc:
            raise IconError(str(exc)) from exc
        actual=_read_all(r,MAX_STORE_ITEM)
        end=os.fstat(r)
        final=os.stat(name,dir_fd=fd,follow_symlinks=False)
        if (_identity(st)!=_identity(initial) or _identity(end)!=_identity(final)
                or initial.st_nlink!=1 or end.st_nlink!=1 or end.st_uid!=os.geteuid()
                or stat.S_IMODE(end.st_mode)&0o077
                or initial.st_ctime_ns!=end.st_ctime_ns or end.st_ctime_ns!=final.st_ctime_ns or actual!=data):
            raise IconError("Contenido del almacén no coincide con su huella. No se sobrescribe.")
    finally:
        os.close(r)
    return True


def put(state_fd: int, kind: str, data: bytes, extension: str) -> str:
    """Crear recurso direccionado por contenido sin sobrescribir ni seguir enlaces.

    Se llama bajo el bloqueo del journal. La publicación mediante link es
    exclusiva. Si algo falla, no se ha modificado .directory.
    """
    from .backend import _write_all
    allowed={ICONS:{"svg","png"},PREVIEWS:{"html"}}
    if kind not in allowed or extension not in allowed[kind] or not 0<len(data)<=MAX_STORE_ITEM:
        raise IconError("Recurso de almacén no admitido.")
    name=hashlib.sha256(data).hexdigest()+"."+extension
    fd=_private_directory(state_fd,kind)
    try:
        if _check_existing(fd,name,data):
            return name
        temp=".gfs-icon-"+uuid.uuid4().hex+".tmp"
        writer=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_CLOEXEC|os.O_NOFOLLOW,0o600,dir_fd=fd)
        try:
            try:
                _write_all(writer,data)
                os.fsync(writer)
            finally:
                os.close(writer)
            os.link(temp,name,src_dir_fd=fd,dst_dir_fd=fd,follow_symlinks=False)
        except FileExistsError:
            # No sobrescribir si otro proceso publicó un nombre igual.
            if not _check_existing(fd,name,data):
                raise IconError("Recurso desapareció durante la publicación.")
        finally:
            os.unlink(temp,dir_fd=fd)
        os.fsync(fd)
        if not _check_existing(fd,name,data):
            raise IconError("Fallo al verificar el recurso publicado.")
        return name
    finally:
        os.close(fd)


def image_uri(asset: IconAsset) -> str:
    return f"data:{asset.mime};base64,"+base64.b64encode(asset.data).decode("ascii")


STYLE = """
*{box-sizing:border-box}body{margin:0;background:#141719;color:#edf0f2;font:15px/1.5 system-ui,sans-serif}
main{width:min(1040px,100%);margin:auto;padding:28px 20px 46px}header{display:flex;align-items:center;gap:14px;border-bottom:1px solid #343b40;padding:0 0 20px;margin-bottom:26px}
.mark{border:1px solid #7e633b;background:#2c2720;color:#e7ad50;font-weight:800;font-size:30px;width:50px;height:50px;display:grid;place-items:center;border-radius:12px}
h1{font-size:23px;margin:0;letter-spacing:-.03em}h2{font-size:17px;margin:24px 0 12px}p{margin:3px 0;color:#aab3ba}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:13px}.tile{background:#202529;border:1px solid #373f44;border-radius:12px;display:grid;justify-items:center;padding:16px;gap:5px}
.tile img{width:128px;height:128px;object-fit:contain}.tile strong{font-size:14px}.tile small,small{color:#aab3ba}
.stage{display:grid;grid-template-columns:1fr 1fr;gap:12px}.stage>div{border:1px solid #414a51;border-radius:12px;min-height:320px;display:grid;place-items:center;align-content:center;gap:12px;background:#21272b}
.stage>div.light{background:#e8edf0;color:#253039}.sizes{display:flex;flex-wrap:wrap;gap:12px;align-items:end;justify-content:center;max-width:100%}.size{display:grid;justify-items:center;gap:5px;font-size:12px}
img{object-fit:contain}.palette{display:flex;flex-wrap:wrap;gap:10px}.chip{padding:10px 12px;background:#202529;border:1px solid #373f44;border-radius:8px;display:flex;align-items:center;gap:8px}.swatch{width:23px;height:23px;border-radius:5px;border:1px solid #ffffff44}
code{font:12px ui-monospace,monospace;color:#e7ad50;word-break:break-all}
@media(max-width:600px){.stage{grid-template-columns:1fr}.stage>div{min-height:270px}}
"""

def _html(title: str, content: str) -> bytes:
    # Sin scripts, sin red. CSP incluso si se abre como fichero local.
    return (f'<!doctype html><html lang="es"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; style-src \'unsafe-inline\'; base-uri \'none\'">'
            f'<title>{html.escape(title)}</title><style>{STYLE}</style><main><header><div class="mark">G</div><div><h1>{html.escape(title)}</h1>'
            f'<p>GEOFRONT Folder Studio · 1.0.0</p></div></header>{content}</main></html>').encode("utf-8")


def preview_html(asset: IconAsset, name: str = "Vista previa") -> bytes:
    uri=image_uri(asset)
    def pict(n: int) -> str:
        # A single data URI in CSS; each size shows the very same icon.
        return f'<span role="img" aria-label="Icono a {n} píxeles" class="view-icon" style="width:{n}px;height:{n}px"></span>'
    def stage(light: bool) -> str:
        sizes="".join(f'<div class="size">{pict(n)}<span>{n} px</span></div>' for n in (16,32,48,64,96))
        return f'<div class="{"light" if light else ""}"><span>{"Fondo claro" if light else "Fondo oscuro"}</span>{pict(176)}<div class="sizes">{sizes}</div></div>'
    style=f'<style>.view-icon{{display:block;background-image:url("{uri}");background-size:contain;background-repeat:no-repeat;background-position:center}}</style>'
    return _html("Vista previa del icono",f'{style}<h2>{html.escape(name)}</h2><p>{asset.extension.upper()} · {asset.width} × {asset.height} px · no se ha aplicado a ninguna carpeta</p><div class="stage">{stage(False)}{stage(True)}</div><h2>Huella del recurso</h2><code>{asset.digest}</code>')


def gallery_html() -> bytes:
    colors=list(PALETTE)
    tiles=[]
    for i,(shape,(name,*_)) in enumerate(SHAPES.items()):
        asset=design_asset(Design(shape,colors[i%len(colors)],"gfs"))
        tiles.append(f'<div class="tile"><img src="{image_uri(asset)}" alt="{name}"><strong>{name}</strong><code>{shape}</code></div>')
    symtiles=[]
    for symbol,(name,_) in SYMBOLS.items():
        asset=design_asset(Design("clasica","ambar",symbol))
        symtiles.append(f'<div class="tile"><img src="{image_uri(asset)}" alt="{name}"><strong>{name}</strong><code>{symbol}</code></div>')
    palette="".join(f'<div class="chip"><span class="swatch" style="background:{col}"></span><span>{name}<br><code>{col}</code></span></div>' for name,col in PALETTE.items())
    return _html("Biblioteca de diseños",f'<p>Ocho siluetas originales y símbolos que pueden combinarse con cualquier forma. Muestras reales del motor SVG.</p><h2>Formas</h2><div class="grid">{"".join(tiles)}</div><h2>Colores</h2><div class="palette">{palette}</div><h2>Símbolos</h2><div class="grid">{"".join(symtiles)}</div><h2>Probar un diseño</h2><p><code>python3 gfs.py preview --shape tecnica --color ambar --symbol gfs --yes</code></p>')
