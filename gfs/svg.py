"""Subconjunto SVG estático y conservador. Nunca evalúa ni resuelve recursos."""
from __future__ import annotations
import re
import math
import xml.etree.ElementTree as ET
from .raster import IconError

NS = "http://www.w3.org/2000/svg"
ET.register_namespace("", NS)
MAX_SVG = 256 * 1024
NUM = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?"
NUM_RX = re.compile(NUM)
ID = re.compile(r"[A-Za-z_][A-Za-z0-9_.-]{0,63}\Z")
LOCAL_URL = re.compile(r"url\(#([A-Za-z_][A-Za-z0-9_.-]{0,63})\)\Z")
HEX = re.compile(r"#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{4}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})\Z")
NAMED = frozenset("none currentColor transparent black white red green blue yellow orange purple gray grey silver navy teal aqua fuchsia magenta lime maroon olive cyan".split())
PRESENT = {"fill","stroke","color","stroke-width","stroke-linecap","stroke-linejoin","stroke-miterlimit",
           "fill-rule","clip-rule","fill-opacity","stroke-opacity","opacity","transform","id"}
ATTRS = {
    "svg": PRESENT | {"viewBox","width","height","preserveAspectRatio","version"},
    "g": PRESENT, "path": PRESENT | {"d"}, "rect": PRESENT | {"x","y","width","height","rx","ry"},
    "circle": PRESENT | {"cx","cy","r"}, "ellipse": PRESENT | {"cx","cy","rx","ry"},
    "line": PRESENT | {"x1","y1","x2","y2"}, "polygon": PRESENT | {"points"},
    "polyline": PRESENT | {"points"}, "defs": {"id"},
    "linearGradient": {"id","x1","y1","x2","y2","gradientUnits","gradientTransform","spreadMethod"},
    "radialGradient": {"id","cx","cy","r","fx","fy","gradientUnits","gradientTransform","spreadMethod"},
    "stop": {"id","offset","stop-color","stop-opacity"},
    "title": set(), "desc": set(),
}
GEOMETRY = {"g","path","rect","circle","ellipse","line","polygon","polyline"}
GRADIENTS = {"linearGradient","radialGradient"}
TRANSFORMS = {"matrix":(6,), "translate":(1,2), "scale":(1,2), "rotate":(1,3), "skewX":(1,), "skewY":(1,)}
ENUM = {"stroke-linecap":{"butt","round","square"},"stroke-linejoin":{"miter","round","bevel"},
        "fill-rule":{"nonzero","evenodd"},"clip-rule":{"nonzero","evenodd"},
        "gradientUnits":{"objectBoundingBox","userSpaceOnUse"},"spreadMethod":{"pad","reflect","repeat"},
        "version":{"1.0","1.1","2.0"}}
NUM_ATTRS = {"x","y","x1","x2","y1","y2","cx","cy","fx","fy","r","rx","ry","width","height","stroke-width","stroke-miterlimit"}
NONNEG = {"r","rx","ry","width","height","stroke-width","stroke-miterlimit"}


def _num(value: str, limit: float = 4096) -> float:
    if not NUM_RX.fullmatch(value):
        raise IconError("Número SVG inválido.")
    n = float(value)
    if not math.isfinite(n) or abs(n) > limit:
        raise IconError("Número SVG fuera de límites.")
    return n


def _numbers(value: str, max_n=4096, limit=4096) -> list[float]:
    vals = NUM_RX.findall(value)
    if len(vals) > max_n or re.sub(NUM, "", value).strip(" ,\n\t\r"):
        raise IconError("Lista numérica SVG inválida.")
    return [_num(v,limit) for v in vals]


def _color(value: str, *, refs: list[str] | None = None) -> str:
    if HEX.fullmatch(value) or value in NAMED:
        return value
    m = LOCAL_URL.fullmatch(value)
    if refs is not None and m:
        refs.append(m.group(1))
        return value
    # CSS libre, estilos, rgb/var y URLs ajenas quedan fuera del subconjunto.
    raise IconError("Color/referencia SVG no admitido.")


def _transform(value: str) -> None:
    rest = value.strip()
    count = 0
    while rest:
        match = re.match(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^()]*)\)",rest)
        if not match:
            raise IconError("Transformación SVG inválida.")
        kind = match.group(1)
        values = _numbers(match.group(2),6)
        if len(values) not in TRANSFORMS[kind]:
            raise IconError("Número de parámetros de transformación inválido.")
        if (kind=="matrix" and any(abs(v)>16 for v in values[:4])) or (kind=="scale" and any(abs(v)>16 for v in values)):
            raise IconError("Escala SVG excesiva.")
        count+=1
        if count > 8:
            raise IconError("Demasiadas transformaciones SVG.")
        rest = rest[match.end():].lstrip(" ,\t\r\n")


def _path(value: str) -> None:
    if not value or len(value)>32768 or not re.match(r"\s*[Mm]",value):
        raise IconError("Ruta SVG inválida.")
    numbers = NUM_RX.findall(value)
    if len(numbers) > 4096:
        raise IconError("Ruta SVG demasiado compleja.")
    extra = re.sub(NUM, "", value)
    if re.sub(r"[MmZzLlHhVvCcSsQqTtAa,\s]", "", extra):
        raise IconError("Comando de ruta SVG no admitido.")
    for number in numbers:
        _num(number)


def normalize_svg(data: bytes) -> tuple[bytes,int,int]:
    if len(data)>MAX_SVG or not data:
        raise IconError("SVG vacío o superior a 256 KiB.")
    try:
        s = data.decode("utf-8-sig")
    except UnicodeError as exc:
        raise IconError("SVG debe ser UTF-8.") from exc
    # No DTD, entidades declaradas, CDATA, comentarios, instrucciones ni XML externo.
    body = re.sub(r"^\s*<\?xml\s+[^?]{1,200}\?>", "", s, count=1)
    if "<!" in body or "<?" in body or "\x00" in body:
        raise IconError("DTD, entidades, comentarios o instrucciones XML no admitidos.")
    try:
        root = ET.fromstring(body)
    except ET.ParseError as exc:
        raise IconError("XML SVG inválido.") from exc
    if root.tag != f"{{{NS}}}svg":
        raise IconError("Se requiere SVG con namespace estándar.")
    ids: dict[str,str] = {}
    refs: list[str] = []
    count = 0
    total_path = 0
    # Iterativo, evita recurrir sobre profundidad externa no validada.
    stack = [(root,0,None,0)]
    while stack:
        node, depth, parent, transforms = stack.pop()
        transforms += int("transform" in node.attrib or "gradientTransform" in node.attrib)
        if transforms > 3:
            raise IconError("Demasiadas transformaciones SVG anidadas.")
        count += 1
        if count>512 or depth>16:
            raise IconError("SVG demasiado complejo.")
        if not isinstance(node.tag,str) or not node.tag.startswith("{"+NS+"}"):
            raise IconError("Namespace SVG no permitido.")
        tag = node.tag.split("}",1)[1]
        if tag not in ATTRS or (tag=="svg" and depth):
            raise IconError(f"Elemento SVG no permitido: {tag}.")
        if parent is not None:
            allowed = (tag in GEOMETRY | {"defs","title","desc"} if parent=="svg" else
                       tag in GEOMETRY | {"title","desc"} if parent=="g" else
                       tag in GRADIENTS if parent=="defs" else
                       tag=="stop" if parent in GRADIENTS else False)
            if not allowed:
                raise IconError("Anidación SVG no admitida.")
        if len(node.attrib)>32:
            raise IconError("Demasiados atributos SVG.")
        if tag in {"title","desc"}:
            if node.text and len(node.text)>256:
                raise IconError("Texto descriptivo SVG demasiado largo.")
        elif node.text and node.text.strip():
            raise IconError("Texto SVG libre no permitido.")
        if node.tail and node.tail.strip():
            raise IconError("Texto fuera de elemento SVG.")
        for key, raw in list(node.attrib.items()):
            v = raw.strip()
            if key not in ATTRS[tag] or not v or len(v)>32768:
                raise IconError(f"Atributo SVG no permitido o vacío: {key}.")
            if key=="id":
                if not ID.fullmatch(v) or v in ids:
                    raise IconError("ID SVG inválido o duplicado.")
                ids[v]=tag
            elif key in ("fill","stroke","color","stop-color"):
                _color(v, refs=refs if key in ("fill","stroke") else None)
            elif key in ("opacity","fill-opacity","stroke-opacity","stop-opacity","offset"):
                number = _num(v[:-1],100)/100 if v.endswith("%") else _num(v,1)
                if not 0<=number<=1:
                    raise IconError("Opacidad/desplazamiento SVG fuera de rango.")
            elif key in NUM_ATTRS:
                if v.endswith("%"):
                    if tag not in GRADIENTS:
                        raise IconError("Porcentajes geométricos fuera de gradiente no admitidos.")
                    val = _num(v[:-1],100)
                else:
                    val = _num(v[:-2] if v.endswith("px") else v,4096)
                if key in NONNEG and val<0:
                    raise IconError("Dimensión SVG negativa.")
                if key=="stroke-width" and val>128:
                    raise IconError("Trazo SVG excesivo.")
            elif key == "d":
                _path(v)
                total_path += len(v)
                if total_path>100000:
                    raise IconError("Geometría SVG demasiado compleja.")
            elif key == "points":
                pts = _numbers(v)
                if len(pts)<4 or len(pts)%2:
                    raise IconError("Puntos SVG inválidos.")
            elif key in ("transform","gradientTransform"):
                _transform(v)
            elif key == "viewBox":
                vals = _numbers(v,4)
                if len(vals)!=4 or not (1<=vals[2]<=4096 and 1<=vals[3]<=4096):
                    raise IconError("viewBox SVG fuera de límites.")
            elif key == "preserveAspectRatio":
                if not re.fullmatch(r"(?:none|x(?:Min|Mid|Max)Y(?:Min|Mid|Max)(?: (?:meet|slice))?)",v):
                    raise IconError("preserveAspectRatio no admitido.")
            elif key in ENUM and v not in ENUM[key]:
                raise IconError("Valor SVG no admitido.")
            node.attrib[key] = v
        if tag == "path" and "d" not in node.attrib:
            raise IconError("Ruta sin d.")
        # Limpiar espacios no semánticos; mantiene serialización idempotente.
        if tag not in {"title","desc"}:
            node.text=None
        node.tail=None
        stack.extend((child,depth+1,tag,transforms) for child in reversed(list(node)))
    for ref in refs:
        if ids.get(ref) not in GRADIENTS:
            raise IconError("Solo se admiten referencias a gradientes locales definidos.")
    view = _numbers(root.attrib["viewBox"],4) if "viewBox" in root.attrib else None
    def dimension(name: str, fallback: float | None) -> float:
        if name in root.attrib:
            val=root.attrib[name]
            return _num(val[:-2] if val.endswith("px") else val)
        if fallback is None:
            raise IconError("SVG sin dimensiones ni viewBox.")
        return fallback
    w,h=dimension("width",view[2] if view else None),dimension("height",view[3] if view else None)
    if not (1<=w<=4096 and 1<=h<=4096):
        raise IconError("Dimensiones SVG fuera de límites.")
    if view is None:
        root.set("viewBox",f"0 0 {w:g} {h:g}")
    # Limitar resolución nominal que podría elegir un renderizador por defecto.
    ratio=min(1.,1024/max(w,h))
    outw,outh=max(1,round(w*ratio)),max(1,round(h*ratio))
    root.set("width",str(outw));root.set("height",str(outh))
    # No declaraciones XML, namespaces ajenos, scripts, CSS ni URLs externas.
    out=ET.tostring(root, encoding="utf-8", short_empty_elements=True)+b"\n"
    if len(out)>MAX_SVG:
        raise IconError("SVG normalizado demasiado grande.")
    return out,outw,outh
