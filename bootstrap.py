#!/usr/bin/env python3
"""Arranque sin Qt. Diagnóstico de solo lectura y preparación explícita de Qt."""
from __future__ import annotations
from gfs.i18n import tr, detail, initialize, language

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).absolute().parent
BINDINGS = ("PySide6", "PyQt6", "PyQt5")
PACKAGES = ("python3-pyside6.qtwidgets", "python3-pyside6.qtsvg")
TITLE = "GEOFRONT Folder Studio · Preparación 1.0.0"
PROBE = r"""
import importlib, json, sys
if sys.version_info < (3, 10):
    raise RuntimeError("Python 3.10 o posterior requerido")
binding = sys.argv[1]
try:
    C, G, W, S = [importlib.import_module(binding + "." + m)
                  for m in ("QtCore", "QtGui", "QtWidgets", "QtSvg")]
except ModuleNotFoundError as exc:
    if exc.name in (binding, *(binding + "." + m for m in ("QtCore","QtGui","QtWidgets","QtSvg"))):
        print("GFS_MODULE_MISSING", flush=True)
    raise
print("GFS_IMPORT_OK", flush=True)
app = W.QApplication(["geofront-probe"])
renderer = S.QSvgRenderer(C.QByteArray(b'<svg xmlns="http://www.w3.org/2000/svg" width="8" height="8"><rect width="8" height="8"/></svg>'))
if not renderer.isValid():
    raise RuntimeError("QtSvg no puede interpretar SVG")
print(json.dumps({"binding": binding, "qt": C.qVersion(),
                  "python": sys.version.split()[0], "platform": app.platformName()}), flush=True)
"""


def graphical():
    return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def distro():
    result = {}
    try:
        for line in Path("/etc/os-release").read_text(encoding="utf-8").splitlines():
            key, sep, value = line.partition("=")
            if sep and key in ("ID", "ID_LIKE", "VERSION_ID", "PRETTY_NAME"):
                result[key] = value.strip().strip('"').strip("'")
    except (OSError, UnicodeError):
        pass
    return result


def candidates():
    home = Path.home()
    data = Path(os.environ.get("XDG_DATA_HOME", ""))
    if not data.is_absolute():
        data = home / ".local/share"
    paths = [ROOT / ".venv/bin/python"]
    if data.is_relative_to(home) and ".." not in data.parts:
        paths.append(data / "geofront-folder-studio/runtime/venv/bin/python")
    paths.extend([Path("/usr/bin/python3"), Path(sys.executable)])
    return list(dict.fromkeys(str(p) for p in paths if p.is_file() and os.access(p, os.X_OK)))


def probe():
    reports = []
    env = os.environ.copy()
    # Pruebas sin pantalla no implican validación de KDE real.
    if not graphical():
        env["QT_QPA_PLATFORM"] = "offscreen"
    for interpreter in candidates():
        for binding in BINDINGS:
            try:
                result = subprocess.run([interpreter, "-E", "-s", "-B", "-c", PROBE, binding],
                                        env=env, cwd=ROOT, stdin=subprocess.DEVNULL,
                                        capture_output=True, text=True, errors="replace", timeout=10)
                # A broken library, wrong Python, timeout or platform failure is not a missing package.
                imported = "GFS_MODULE_MISSING" not in result.stdout.splitlines()
                if result.returncode == 0:
                    current = json.loads(result.stdout.splitlines()[-1])
                    if current["binding"] == binding and current["platform"]:
                        current["interpreter"] = interpreter
                        return current, reports
                tail = (result.stderr or result.stdout).strip().splitlines()[-3:]
                # solo un resumen, no volcar el entorno ni las rutas de los documentos
                reports.append((interpreter, binding, imported, " ".join(tail)[:550]))
            except (OSError, subprocess.TimeoutExpired, ValueError, KeyError, IndexError) as exc:
                # Si el sondeo se bloqueó no asumir que faltan paquetes.
                reports.append((interpreter, binding, True, str(exc)[:300]))
    return None, reports


def native_dialog():
    for path in ("/usr/bin/kdialog", "/usr/bin/zenity"):
        if graphical() and os.access(path, os.X_OK):
            return path
    return None


def dialog(kind, message):
    native = native_dialog()
    if not native:
        print(message, file=sys.stderr)
        return False
    if native.endswith("kdialog"):
        option = {"ask": "--yesno", "error": "--error", "info": "--msgbox"}[kind]
        args = [native, "--title", tr(TITLE), option, message]
        if kind == "ask":
            args += ["--yes-label", tr('Instalar dependencias'), "--no-label", tr('Cancelar')]
    else:
        option = {"ask": "--question", "error": "--error", "info": "--info"}[kind]
        args = [native, option, "--title=" + tr(TITLE), "--text=" + message]
        if kind == "ask":
            args += ["--default-cancel", "--ok-label="+tr("Instalar dependencias"), "--cancel-label="+tr("Cancelar")]
    try:
        env=os.environ.copy()
        # Native dialog buttons follow this process, without changing session settings.
        env["LANGUAGE"]=language()
        return subprocess.run(args, stdin=subprocess.DEVNULL, env=env).returncode == 0
    except OSError:
        print(message, file=sys.stderr)
        return False


def instructions():
    return (tr('GEOFRONT necesita Python 3.10+ y Qt Widgets + QtSvg.\n\nKubuntu 26.04: python3-pyside6.qtwidgets y python3-pyside6.qtsvg.\nCachyOS actualizado: pyside6 (alternativa: python-pyqt6 y qt6-svg).\nPuedes instalar los paquetes oficiales mediante el gestor del sistema. No uses sudo para ejecutar GEOFRONT.\nSi Qt está instalado pero no inicia, revisa la sesión gráfica y los detalles del diagnóstico. Consulta GUIA_INSTALACION.html o README.md.'))


def report(selected, failures):
    info = distro()
    lines = [tr('GEOFRONT 1.0.0 · Diagnóstico (sin modificaciones)'),
             tr('Sistema: ') + info.get("PRETTY_NAME", tr('No identificado')),
             tr('Escritorio: ') + os.environ.get("XDG_CURRENT_DESKTOP", tr('No indicado')),
             tr('Sesión gráfica: ') + (tr("sí") if graphical() else tr('no (sondeo offscreen)')),
             "KDialog/Zenity: " + (native_dialog() or tr('no disponible'))]
    for binary in ("dolphin", "pkexec", "kwriteconfig6", "dbus-send"):
        lines.append(binary + ": " + (tr("disponible") if shutil.which(binary) else tr('no encontrado')))
    if selected:
        lines.extend(["Python: " + selected["python"] + " · " + selected["interpreter"],
                      "Qt: " + selected["binding"] + " " + selected["qt"],
                      tr("Plataforma Qt: ") + selected["platform"], tr('Resultado: compatible para el arranque.')])
    else:
        lines.append(tr('Resultado: no se pudo iniciar un Qt compatible.'))
        for py, binding, imported, error in failures:
            lines.append(f"{py} · {binding} · {tr('fallo durante la comprobación') if imported else tr('importación fallida')}: {error}")
        lines.extend(["", instructions()])
    return "\n".join(lines)


def can_prepare(failures):
    system = distro()
    # No interpretar un fallo de QPA/SVG o un sondeo inconcluso como ausencia de paquetes.
    return (bool(failures) and not any(item[2] for item in failures)
            and system.get("ID") == "ubuntu" and system.get("VERSION_ID") == "26.04"
            and "kde" in os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
            and graphical() and native_dialog() is not None
            and all(os.access(p, os.X_OK) for p in ("/usr/bin/pkexec", "/usr/bin/apt-get")))


def prepare():
    if not dialog("ask",
        tr('Faltan las dependencias gráficas de GEOFRONT.\n\n¿Quieres instalar los paquetes oficiales de Qt para Python de Kubuntu?\n')
        + ", ".join(PACKAGES) + tr('\n\nLa instalación de paquetes usa Internet y puede pedir la contraseña de administrador mediante el diálogo del sistema. APT puede añadir o actualizar dependencias; no se permiten eliminaciones. No se modificarán repositorios ni se ejecutará GEOFRONT como administrador. Puedes cancelar y prepararlas por tu cuenta.')):
        return False
    # Solo ejecutables del sistema y argumentos constantes; ningún código de GEOFRONT
    # ni ruta elegida por el usuario se ejecuta en el proceso privilegiado.
    command = ["/usr/bin/pkexec", "--disable-internal-agent", "/usr/bin/apt-get", "--yes", "--no-remove",
               "--no-install-recommends", "install", *PACKAGES]
    env = {k: os.environ[k] for k in ("LANG", "LC_ALL", "DISPLAY", "WAYLAND_DISPLAY",
           "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS") if k in os.environ}
    env["PATH"] = "/usr/sbin:/usr/bin:/sbin:/bin"
    env["HOME"] = str(Path.home())
    try:
        # No matar APT por tiempo de espera. El gestor del sistema conserva el control.
        with tempfile.TemporaryFile() as output:
            result = subprocess.run(command, cwd="/", env=env, stdin=subprocess.DEVNULL,
                                    stdout=output, stderr=subprocess.STDOUT)
            output.seek(max(0, output.tell() - 3000))
            detail = output.read().decode("utf-8", "replace")
        if result.returncode == 0:
            return True
        dialog("error", tr('No se completó la preparación de Qt. Puede haberse cancelado la autorización o estar ocupado el gestor de paquetes. No se ha instalado GEOFRONT. No se repetirá automáticamente.\n\n') + detail)
    except OSError as exc:
        dialog("error", tr('No se pudo abrir el gestor de paquetes: ') + str(exc))
    return False


def main(args=None):
    initialize()
    args = list(sys.argv[1:] if args is None else args)
    if os.geteuid() == 0:
        print(tr('GEOFRONT: no ejecutar como administrador.'), file=sys.stderr)
        return 1
    if args == ["--version"]:
        print("GEOFRONT Folder Studio 1.0.0")
        return 0
    diagnose = args in (["--diagnostico"], ["--diagnostico-gui"], ["--comprobar-qt"])
    selected, failures = probe()
    if diagnose:
        details = report(selected, failures)
        if args != ["--comprobar-qt"] or not selected:
            print(details)
        if args == ["--diagnostico-gui"]:
            dialog("info" if selected else "error", details)
        return 0 if selected else 1
    # La preparación de paquetes solo se ofrece al abrir explícitamente instalar.sh;
    # no al abrir el editor, reparar un acceso, ni ante un fallo de plataforma Qt.
    if not selected and args == ["--gestionar", "--accion", "install"] and can_prepare(failures):
        if not prepare():
            return 1
        selected, failures = probe()
    if not selected:
        details = report(None, failures)
        print(details, file=sys.stderr)
        if not native_dialog() and graphical() and shutil.which("xdg-open"):
            try:
                subprocess.Popen(["xdg-open", str(ROOT / ("GUIA_INSTALACION.html" if language()=="es" else "INSTALLATION_GUIDE.html"))],
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError:
                pass
        else:
            dialog("error", details)
        return 1
    script = "gfs_gui.py"
    if args[:1] == ["--gestionar"]:
        script = "setup_gui.py"
        args = args[1:]
    env = os.environ.copy()
    env["GFS_QT_BINDING"] = selected["binding"]
    if not graphical():
        env["QT_QPA_PLATFORM"] = selected["platform"]
    # Mismo ejecutable y entorno que se comprobaron. No se interpreta la selección.
    os.execve(selected["interpreter"], [selected["interpreter"], "-E", "-s", "-B",
              str(ROOT / script), *args], env)


if __name__ == "__main__":
    raise SystemExit(main())
