"""Qt Widgets. Preferir Qt 6; compatible también con PyQt5."""
from importlib import import_module
import os

forced = os.environ.get("GFS_QT_BINDING")
bindings = ("PySide6", "PyQt6", "PyQt5")
if forced not in (None, *bindings):
    raise ImportError("Qt seleccionado no válido.")

for BINDING in ((forced,) if forced else bindings):
    try:
        QtCore, QtGui, QtWidgets, QtSvg = (import_module(f"{BINDING}.{m}") for m in
                                           ("QtCore", "QtGui", "QtWidgets", "QtSvg"))
        break
    except ImportError:
        continue
else:
    raise ImportError("No hay una vinculación Qt compatible (PySide6, PyQt6 o PyQt5 con QtSvg).")


def enum(cls, group, name):
    return getattr(getattr(cls, group, cls), name)


def run_dialog(dialog):
    return (getattr(dialog, "exec", None) or dialog.exec_)()


def run_app(app):
    return (getattr(app, "exec", None) or app.exec_)()

def configure_qt_language(app):
    """Use Qt's official catalog if installed, with local fallback for common controls."""
    from .i18n import language
    if not app:
        return
    for translator in getattr(app,"_gfs_translators",[]):
        app.removeTranslator(translator)
    app._gfs_translators=[]
    lang=language()
    QtCore.QLocale.setDefault(QtCore.QLocale("es_ES" if lang=="es" else "en_US"))
    if lang=="en":
        return
    # No extra dependency or download: Qt's standard translation package is optional.
    class Fallback(QtCore.QTranslator):
        def translate(self, context, sourceText, disambiguation=None, n=-1):
            from .translations import QT_ES
            return QT_ES.get(sourceText) if context in ("QPlatformTheme","QDialogButtonBox","QMessageBox","QFileDialog","QColorDialog","QInputDialog","QLineEdit","QWidgetTextControl","QAbstractSpinBox") else None
    translator=Fallback(app)
    app.installTranslator(translator)
    app._gfs_translators.append(translator)
    info=QtCore.QLibraryInfo
    path=getattr(info,"path",getattr(info,"location",None))(enum(info,"LibraryPath","TranslationsPath"))
    for name in ("qtbase_es","qt_es"):
        qt=QtCore.QTranslator(app)
        if qt.load(name,path):
            app.installTranslator(qt)
            app._gfs_translators.append(qt)
            break
