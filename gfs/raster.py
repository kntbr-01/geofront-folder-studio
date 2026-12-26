"""Normalización raster acotada, sin bibliotecas externas ni ejecución de código."""
from __future__ import annotations

import struct
import zlib

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_INPUT = 10 * 1024 * 1024
MAX_SIDE = 1024


class IconError(ValueError):
    """Icono no válido, fuera de límites o con prestaciones no admitidas."""


def _chunk(kind: bytes, data: bytes) -> bytes:
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)


def rgba_png(width: int, height: int, rgba: bytes) -> bytes:
    if not (1 <= width <= MAX_SIDE and 1 <= height <= MAX_SIDE) or len(rgba) != width * height * 4:
        raise IconError("Dimensiones RGBA inválidas.")
    rows = b"".join(b"\0" + rgba[i:i + width * 4] for i in range(0, len(rgba), width * 4))
    return (PNG_MAGIC + _chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 6, 0, 0, 0))
            + _chunk(b"IDAT", zlib.compress(rows, 9)) + _chunk(b"IEND", b""))


def _paeth(a: int, b: int, c: int) -> int:
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    return a if pa <= pb and pa <= pc else b if pb <= pc else c


def _validate_rows(raw: bytes, rowbytes: int, height: int, *, index_depth: int = 0,
                   width: int = 0, palette_count: int = 0) -> None:
    prev = bytearray(rowbytes)
    for y in range(height):
        offset = y * (rowbytes + 1)
        mode = raw[offset]
        if mode > 4:
            raise IconError("Filtro PNG desconocido.")
        if not index_depth:
            continue
        row = bytearray(raw[offset + 1:offset + 1 + rowbytes])
        # Para PNG indexado la unidad de filtrado es siempre 1 byte.
        for i in range(rowbytes):
            a = row[i-1] if i else 0
            b = prev[i]
            c = prev[i-1] if i else 0
            pred = (0, a, b, (a+b)//2, _paeth(a,b,c))[mode]
            row[i] = (row[i] + pred) & 255
        mask = (1 << index_depth) - 1
        for x in range(width):
            bit = x * index_depth
            idx = (row[bit // 8] >> (8 - index_depth - bit % 8)) & mask
            if idx >= palette_count:
                raise IconError("Índice de paleta PNG fuera de rango.")
        prev = row


def normalize_png(data: bytes) -> tuple[bytes, int, int]:
    """Valida estructura/CRC/zlib/filtrado y conserva solo datos de imagen esenciales.

    Admite PNG estático sin Adam7 (profundidades 1, 2, 4 y 8 según tipo).
    Rechaza 16 bits, APNG, datos extra y tamaños desproporcionados.
    """
    if not isinstance(data, bytes) or len(data) > MAX_INPUT or not data.startswith(PNG_MAGIC):
        raise IconError("Firma PNG inválida o archivo superior a 10 MiB.")
    pos = 8
    ihdr = plte = trns = None
    ids: list[bytes] = []
    idat_closed = False
    ended = False
    count = 0
    while pos < len(data):
        count += 1
        if count > 512 or len(data) - pos < 12:
            raise IconError("PNG truncado o demasiados bloques.")
        size = struct.unpack_from(">I", data, pos)[0]
        if size > MAX_INPUT or pos + size + 12 > len(data):
            raise IconError("Bloque PNG inválido.")
        kind = data[pos+4:pos+8]
        payload = data[pos+8:pos+8+size]
        crc = struct.unpack_from(">I", data, pos+8+size)[0]
        if zlib.crc32(kind + payload) & 0xFFFFFFFF != crc:
            raise IconError("CRC PNG incorrecto.")
        if len(kind) != 4 or any(not (65 <= n <= 90 or 97 <= n <= 122) for n in kind) or kind[2] & 32:
            raise IconError("Nombre de bloque PNG inválido.")
        if ihdr is None and kind != b"IHDR":
            raise IconError("IHDR debe ser el primer bloque.")
        if ids and kind != b"IDAT":
            idat_closed = True
        if kind == b"IHDR":
            if ihdr is not None or len(payload) != 13:
                raise IconError("IHDR inválido o duplicado.")
            ihdr = payload
            w, h, depth, typ, compression, filtration, interlace = struct.unpack(">IIBBBBB", ihdr)
            allowed = {0: (1,2,4,8), 2: (8,), 3: (1,2,4,8), 4: (8,), 6: (8,)}
            if (not (1 <= w <= MAX_SIDE and 1 <= h <= MAX_SIDE) or typ not in allowed
                    or depth not in allowed[typ] or (compression, filtration, interlace) != (0,0,0)):
                raise IconError("PNG no admitido: máximo 1024 px, estático, hasta 8 bits y sin entrelazado.")
        elif kind == b"PLTE":
            if plte is not None or trns is not None or ids or typ in (0,4) or not payload or len(payload)%3 or len(payload)>768:
                raise IconError("Paleta PNG inválida.")
            plte = payload
            if typ == 3 and len(plte)//3 > 1<<depth:
                raise IconError("Paleta mayor que la profundidad del PNG.")
        elif kind == b"tRNS":
            if trns is not None or ids or typ in (4,6):
                raise IconError("Transparencia PNG inválida.")
            if typ == 3:
                if plte is None or not 1 <= len(payload) <= len(plte)//3:
                    raise IconError("Transparencia de paleta inválida.")
            elif typ == 0:
                if len(payload) != 2 or struct.unpack(">H", payload)[0] >= 1<<depth:
                    raise IconError("Transparencia de gris inválida.")
            elif typ == 2:
                if len(payload) != 6 or any(v > 255 for v in struct.unpack(">HHH",payload)):
                    raise IconError("Transparencia RGB inválida.")
            trns = payload
        elif kind == b"IDAT":
            if idat_closed or (typ == 3 and plte is None):
                raise IconError("IDAT fuera de orden o paleta ausente.")
            ids.append(payload)
        elif kind == b"IEND":
            if payload or not ids:
                raise IconError("IEND inválido.")
            pos += 12 + size
            if pos != len(data):
                raise IconError("Datos después de IEND.")
            ended = True
            break
        elif kind in (b"acTL", b"fcTL", b"fdAT"):
            raise IconError("PNG animado no admitido.")
        elif not (kind[0] & 32):
            raise IconError("Bloque PNG crítico desconocido.")
        # Los bloques auxiliares, incluidos perfiles/textos comprimidos, nunca se decodifican ni se copian.
        pos += 12 + size
    if not ended or ihdr is None:
        raise IconError("PNG incompleto.")
    channels = {0:1,2:3,3:1,4:2,6:4}[typ]
    rowbytes = (w * channels * depth + 7)//8
    wanted = h * (rowbytes + 1)
    try:
        dc = zlib.decompressobj()
        raw = dc.decompress(b"".join(ids), wanted + 1)
    except zlib.error as exc:
        raise IconError("Flujo zlib PNG inválido.") from exc
    if len(raw) != wanted or not dc.eof or dc.unconsumed_tail or dc.unused_data:
        raise IconError("PNG descomprimido tiene tamaño o flujo inesperado.")
    _validate_rows(raw, rowbytes, h, index_depth=depth if typ == 3 else 0, width=w,
                   palette_count=len(plte)//3 if plte else 0)
    out = PNG_MAGIC + _chunk(b"IHDR", ihdr)
    if typ == 3:
        out += _chunk(b"PLTE", plte)
    if trns is not None:
        out += _chunk(b"tRNS", trns)
    out += _chunk(b"IDAT", zlib.compress(raw, 9)) + _chunk(b"IEND", b"")
    return out, w, h


def _dib_to_png(data: bytes, w: int, h: int) -> bytes:
    if len(data) < 40:
        raise IconError("DIB ICO truncado.")
    header, dw, dh, planes, depth, compression, _, _, _, used, important = struct.unpack_from("<IiiHHIIiiII", data)
    if (header != 40 or dw != w or dh != 2*h or planes != 1
            or depth not in (24,32) or compression != 0 or used or important):
        raise IconError("DIB ICO no admitido: BITMAPINFOHEADER de 24/32 bits BI_RGB.")
    stride = ((w*depth+31)//32)*4
    maskstride = ((w+31)//32)*4
    xor_end = 40 + stride*h
    hasmask = len(data) == xor_end + maskstride*h
    if not hasmask and not (depth == 32 and len(data) == xor_end):
        raise IconError("Tamaño XOR/AND ICO inválido.")
    if len(data) < xor_end:
        raise IconError("DIB truncado.")
    step = depth//8
    any_alpha = depth == 32 and any(data[40+y*stride+x*step+3] for y in range(h) for x in range(w))
    rgba = bytearray()
    for y in range(h):
        source_y = h-1-y
        for x in range(w):
            i = 40 + source_y*stride + x*step
            blue,green,red = data[i:i+3]
            alpha = data[i+3] if any_alpha else 255
            if hasmask and data[xor_end+source_y*maskstride+x//8] & (0x80 >> (x%8)):
                alpha = 0
            rgba.extend((red,green,blue,alpha))
    return rgba_png(w,h,bytes(rgba))


def normalize_ico(data: bytes) -> tuple[bytes,int,int]:
    """Extrae el mayor fotograma admitido y devuelve PNG estático validado."""
    if len(data) < 6 or len(data) > MAX_INPUT:
        raise IconError("Tamaño ICO inválido.")
    reserved, typ, count = struct.unpack_from("<HHH",data)
    if reserved or typ != 1 or not 1 <= count <= 64 or 6+count*16 > len(data):
        raise IconError("Cabecera ICO inválida (CUR no admitido).")
    entries = []
    for i in range(count):
        aw,ah,colors,zero,planes,depth,size,offset = struct.unpack_from("<BBBBHHII",data,6+i*16)
        if zero or not size or offset < 6+count*16 or offset+size > len(data):
            raise IconError("Entrada ICO fuera de límites.")
        w,h = aw or 256, ah or 256
        entries.append((w*h, depth, w,h,offset,size))
    failures = []
    for _, _, w,h,offset,size in sorted(entries,reverse=True):
        frame = data[offset:offset+size]
        try:
            if frame.startswith(PNG_MAGIC):
                png,pw,ph = normalize_png(frame)
                if (pw,ph)!=(w,h):
                    raise IconError("Dimensiones ICO y PNG no coinciden.")
            else:
                png = _dib_to_png(frame,w,h)
            return png,w,h
        except IconError as exc:
            failures.append(str(exc))
    raise IconError("ICO sin fotograma compatible: " + (failures[0] if failures else "sin imágenes"))
