"""Presentation-only translations. Persistent engine values are never localized."""
from __future__ import annotations

import os
import json
import re
from string import Formatter
from functools import lru_cache

from .translations import EN, ES_DISPLAY

OPTIONS = ("auto", "es", "en")
_preference = "auto"

def system_language(env=None):
    env = os.environ if env is None else env
    # LC_ALL and LC_MESSAGES override LANG. GNU LANGUAGE overrides a non-C locale.
    locale = next((env.get(k) for k in ("LC_ALL", "LC_MESSAGES", "LANG") if env.get(k)), "")
    if locale.split(".")[0].upper() in ("C", "POSIX"):
        return "en"
    candidates = env.get("LANGUAGE", "").split(":")
    candidate = next((x for x in candidates if x), locale)
    return "es" if re.split(r"[_@.\-]", candidate.lower())[0] == "es" else "en"

def preference():
    return _preference

def set_language(value):
    global _preference
    if value not in OPTIONS:
        raise ValueError("Invalid language identifier")
    _preference = value

def language():
    return system_language() if _preference == "auto" else _preference

def read_preference():
    # Lazy imports: bootstrap remains usable without Qt and never creates files.
    from .profile import Profile, read_file
    from .xdg import directory
    from .backend import GFSError
    config = Profile().config
    try:
        with directory(config, private_from=config) as fd:
            raw = read_file(fd, "language.json", 4096)
    except FileNotFoundError:
        return "auto"
    try:
        data = json.loads(raw)
        if set(data) != {"schema", "language"} or type(data["schema"]) is not int or data["schema"] != 1 or data["language"] not in OPTIONS:
            raise ValueError
        return data["language"]
    except (TypeError, ValueError, KeyError) as exc:
        raise GFSError("Preferencia de idioma inválida; no se sobrescribirá.") from exc

def initialize():
    from .backend import GFSError
    try:
        set_language(read_preference())
    except (OSError, GFSError, ValueError):
        # A corrupt or unsafe preference is not rewritten; the selector reports it.
        set_language("auto")

def save_preference(value):
    from .profile import Profile, atomic, encode
    from .xdg import directory
    if value not in OPTIONS:
        raise ValueError("Invalid language identifier")
    read_preference()  # Never overwrite an unreadable or unsafe preference.
    config = Profile().config
    with directory(config, create=True, private_from=config) as fd:
        atomic(fd, "language.json", encode({"schema": 1, "language": value}))
    set_language(value)

def tr(source, *values):
    table = EN if language() == "en" else ES_DISPLAY
    translated = table.get(source, source)
    return translated.format(*values) if values else translated

# Technical details are matched as whole messages (not substring replacement).
# Values captured from a path, user name, hash, etc. are kept verbatim.
@lru_cache(maxsize=1)
def _patterns():
    out = []
    for key in EN:
        if "{0" not in key or "!r}" in key or key.startswith("{0} ·") or key.startswith("{0}: Icon") or key.startswith("{0} operaciones"):
            continue
        chunks = []
        fields = []
        for literal, field, spec, conv in Formatter().parse(key):
            chunks.append(re.escape(literal))
            if field is not None:
                chunks.append("(.*?)")
                fields.append(int(field))
        out.append((key, re.compile("".join(chunks), re.S), fields))
    return sorted(out, key=lambda row: len(row[0]), reverse=True)

def detail(value, _depth=0):
    raw = str(value)
    table = EN if language() == "en" else ES_DISPLAY
    if raw in table:
        return table[raw]
    if _depth < 4:
        for key, pattern, fields in _patterns():
            if key not in table:
                continue
            match = pattern.fullmatch(raw)
            if match:
                args = [""] * (max(fields)+1)
                for i, captured in zip(fields, match.groups()):
                    # Only recognized complete nested diagnostics are translated.
                    nested = (
                        (key.startswith(("Operación abortada", "Configuración:", "No se pudo copiar", "No se pudo guardar", "Laboratorio:", "Beta:", "No se pudo notificar", "Programa publicado")) and i==0)
                        or (key.startswith(("Operación pendiente", "Operación Beta no confirmada", "Programa y accesos retirados", "Recurso ", "El GID", "No se ha demostrado", "Ya no se demuestra")) and i==1)
                        or (key.startswith("El grupo del respaldo") and i==0)
                    )
                    if key.startswith("{0} {1} inseguro:"):
                        if i==0:
                            args[i] = ("File" if captured=="Archivo" else table.get(captured,captured)) if language()=="en" else captured
                        elif i in (1,3):
                            args[i]=detail(captured,_depth+1)
                        else:
                            args[i]=captured
                    else:
                        args[i] = detail(captured, _depth+1) if nested else captured
                try:
                    return table[key].format(*args)
                except (ValueError, KeyError, IndexError):
                    break
        for prefix in ("Entrada de menú ajena o insegura: ", "Entrada de menú modificada; no se sobrescribe ni elimina: ", "ICO sin fotograma compatible: ", "Perfil XDG no disponible: "):
            if raw.startswith(prefix):
                return table.get(prefix,prefix) + (detail(raw[len(prefix):],_depth+1) if prefix.startswith(("ICO","Perfil")) else raw[len(prefix):])
    # OS/Qt/third-party diagnostics are retained verbatim rather than guessed.
    return raw

def scope_label(scope):
    return tr("Modo normal" if scope in ("beta", "Beta") else "Modo de prueba")
