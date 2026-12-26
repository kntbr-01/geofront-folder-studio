"""Notificación KIO, sin cambiar preferencias ni ejecutar Dolphin."""
from __future__ import annotations
import os
import shutil
import subprocess
from pathlib import Path
from .backend import GFSError

def refresh(engine,results,*,enabled=True):
    """Notifica exclusivamente URLs de carpetas con cambios confirmados.
    La entrega a D-Bus no confirma que Dolphin haya redibujado el icono.
    """
    changed=[r for r in results if r.get("status") in ("Aplicado","Restaurado")]
    if not changed:
        return "Sin cambios que notificar."
    if not enabled:
        return "Actualización automática desactivada. Pulsa F5 en Dolphin."
    try:
        urls=[]
        for row in changed:
            rel=engine.relative(row["folder"])
            with engine._root(writable=False) as root_fd, engine._target(root_fd,rel,writable=False):
                url=(engine.root/rel).as_uri()
                if url not in urls:
                    urls.append(url)
        if not os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
            raise OSError("No hay bus de sesión disponible.")
        cmd=shutil.which("dbus-send")
        if not cmd:
            raise OSError("dbus-send no está disponible.")
        subprocess.run([cmd,"--session","--type=signal","/","org.kde.KDirNotify.FilesChanged",
                        "array:string:"+",".join(urls)],check=True,timeout=3,capture_output=True)
        return "Aviso enviado a KIO. Si Dolphin no actualiza la vista, pulsa F5."
    except (OSError,GFSError,ValueError,subprocess.SubprocessError) as exc:
        return f"No se pudo notificar a Dolphin ({exc}). Pulsa F5."
