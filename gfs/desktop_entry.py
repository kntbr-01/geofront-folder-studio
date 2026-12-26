"""Editor conservador de .directory; conserva bytes fuera de la clave Icon."""
from __future__ import annotations

import re
from dataclasses import dataclass

MAX_DIRECTORY = 1024 * 1024
BOM = b"\xef\xbb\xbf"
GROUP = "[Desktop Entry]"


class FormatError(ValueError):
    """Configuración que no sabemos modificar sin riesgo."""


@dataclass(frozen=True)
class ParsedDirectory:
    bom: bytes
    lines: tuple[str, ...]
    header: int | None
    end: int
    icon_line: int | None
    icon: str | None
    newline: str


def parse(data: bytes | None) -> ParsedDirectory:
    """Acepta UTF-8 y line endings LF/CRLF, sin interpretar otras claves."""
    data = b"" if data is None else data
    if len(data) > MAX_DIRECTORY:
        raise FormatError(".directory supera 1 MiB.")
    bom = BOM if data.startswith(BOM) else b""
    try:
        text = data[len(bom):].decode("utf-8", errors="strict")
    except UnicodeError as exc:
        raise FormatError(".directory no es UTF-8 válido.") from exc
    if any(ord(c) < 32 and c not in "\t\n\r" for c in text) or "\r" in text.replace("\r\n", ""):
        raise FormatError(".directory contiene controles o saltos de línea no admitidos.")
    parts = text.split("\n")
    lines = tuple([v + "\n" for v in parts[:-1]] + ([parts[-1]] if parts[-1] else []))
    header = None
    end = len(lines)
    icon_line = None
    value = None
    inside = False
    newline = next(("\r\n" if line.endswith("\r\n") else "\n"
                    for line in lines if line.endswith("\n")), "\n")
    for idx, raw in enumerate(lines):
        line = raw.rstrip("\r\n")
        s = line.strip()
        if not s or s.startswith(("#", ";")):
            continue
        if s.startswith("["):
            # KConfig permite propiedades y subgrupos. No editar variantes
            # ambiguas del grupo objetivo ni ficheros globalmente inmutables.
            if s.startswith("[$i]") or (s.startswith(GROUP) and s != GROUP):
                raise FormatError("Grupo Desktop Entry con modificadores o configuración inmutable.")
            if not s.endswith("]"):
                raise FormatError("Cabecera de grupo no reconocida.")
            if inside:
                end = idx
                inside = False
            if s == GROUP:
                if header is not None:
                    raise FormatError("Grupo Desktop Entry duplicado.")
                header = idx
                inside = True
            continue
        if not inside:
            continue
        if "=" not in line:
            raise FormatError("Línea no reconocida en Desktop Entry.")
        key, val = line.split("=", 1)
        key = key.strip()
        if not key:
            raise FormatError("Clave vacía.")
        if key == "EmptyIcon" or key.startswith("EmptyIcon["):
            raise FormatError("EmptyIcon presente: se omite para preservar su semántica.")
        if key.startswith("Icon[") or "\\" in key:
            # No se intenta interpretar claves escapadas ni flags/localizaciones.
            raise FormatError("Clave Icon con modificadores o clave escapada.")
        if key == "Icon":
            if icon_line is not None:
                raise FormatError("Clave Icon duplicada.")
            icon_line = idx
            value = val.strip()
    return ParsedDirectory(bom, lines, header, end, icon_line, value, newline)


def set_icon(data: bytes | None, icon: str) -> bytes:
    if not icon or icon != icon.strip() or any(c in icon for c in "\r\n\x00\\$"):
        raise FormatError("Valor Icon no admitido.")
    parsed = parse(data)
    lines = list(parsed.lines)
    if parsed.icon_line is not None:
        i = parsed.icon_line
        line = lines[i]
        ending = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
        prefix = line.split("=", 1)[0] + "="
        lines[i] = prefix + icon + ending
    elif parsed.header is None:
        if lines and not lines[-1].endswith("\n"):
            lines[-1] += parsed.newline
        lines.extend([GROUP + parsed.newline, "Icon=" + icon + parsed.newline])
    else:
        i = parsed.end
        if i and not lines[i - 1].endswith("\n"):
            lines[i - 1] += parsed.newline
        lines.insert(i, "Icon=" + icon + parsed.newline)
    result = parsed.bom + "".join(lines).encode("utf-8")
    if len(result) > MAX_DIRECTORY:
        raise FormatError("El resultado supera el límite de .directory.")
    return result
