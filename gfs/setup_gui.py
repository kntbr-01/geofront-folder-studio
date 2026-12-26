"""Instalación privada para KDE: sin sudo, sin red y sin borrar datos."""
from __future__ import annotations
from .i18n import tr, detail, initialize, language, preference, save_preference
import argparse
import os
from pathlib import Path
import subprocess
import sys

import installer
from . import __version__
from .gui import APP_ICON,STYLE,label,button,panel,YES,NO,OK,PLAIN,ERRORS
from .qt_compat import QtCore as C,QtGui as G,QtWidgets as W,enum,run_dialog,run_app,configure_qt_language
from .ux_messages import friendly_error

class SetupWindow(W.QDialog):
    def __init__(self, source=installer.SOURCE, parent=None, requested=None):
        super().__init__(parent)
        self.source=Path(source)
        self.requested=requested
        self.setWindowTitle(tr('GEOFRONT · Gestor de instalación {0}', __version__))
        self.setWindowIcon(G.QIcon(str(APP_ICON)))
        self.resize(690,585)
        self.setMinimumSize(570,490)
        self.busy=False
        layout=W.QVBoxLayout(self)
        layout.setContentsMargins(21,19,21,17)
        layout.setSpacing(12)
        head=W.QHBoxLayout()
        logo=W.QLabel()
        logo.setPixmap(G.QIcon(str(APP_ICON)).pixmap(64,64))
        head.addWidget(logo)
        titles=W.QVBoxLayout()
        titles.addWidget(label("GEOFRONT / Folder Studio","brand"))
        titles.addWidget(label(tr('Gestor de instalación · {0} · KDE Plasma', __version__),"muted"))
        head.addLayout(titles,1)
        layout.addLayout(head)

        state,sl=panel()
        state_title=W.QHBoxLayout()
        state_title.addWidget(label(tr('Estado de la instalación'),"heading"),1)
        self.installed_badge=label(tr('Comprobando…'),"badge")
        state_title.addWidget(self.installed_badge)
        sl.addLayout(state_title)
        self.scope=label(tr('Instalación de usuario, sin administrador. No descarga dependencias ni modifica el tema.'),"muted",True)
        sl.addWidget(self.scope)
        self.access=label("","section",True)
        sl.addWidget(self.access)
        self.previous=label("","muted",True)
        sl.addWidget(self.previous)
        layout.addWidget(state)
        actions,al=panel()
        al.addWidget(label(tr('Gestionar GEOFRONT'),"heading"))
        self.install_btn=button(tr('Instalar GEOFRONT 1.0.0'),lambda:self.perform("install"),True)
        self.open_btn=button(tr('Abrir Folder Studio'),self.open_program,True)
        al.addWidget(self.install_btn)
        al.addWidget(self.open_btn)
        self.menu_btn=button(tr('Activar acceso desde Dolphin'),self.toggle_menu)
        al.addWidget(self.menu_btn)
        self.repair_btn=button(tr('Reparar accesos KDE y Dolphin…'),lambda:self.perform("repair-access"))
        al.addWidget(self.repair_btn)
        self.remove_btn=button(tr('Desinstalar 1.0.0…'),lambda:self.perform("uninstall"))
        al.addWidget(self.remove_btn)
        al.addWidget(label(tr('Desinstalar conserva iconos personalizados, favoritos, configuración, GFS-PRUEBA, historial y respaldos. No se modifican las versiones anteriores.'),"muted",True))
        layout.addWidget(actions)
        self.message=label("","status",True)
        layout.addWidget(self.message)
        row=W.QHBoxLayout()
        self.detail_btn=button(tr('Ver información técnica'),self.details)
        self.detail_btn.setEnabled(False)
        row.addWidget(self.detail_btn)
        row.addStretch()
        self.close_btn=button(tr('Cerrar'),self.reject)
        row.addWidget(self.close_btn)
        layout.addLayout(row)
        self.last_detail=""
        self.state={}
        self.reload()
        if requested and not self.last_detail:
            names={"install":tr('Pulsa Instalar para preparar esta versión.'),
                   "uninstall":tr('Pulsa Desinstalar para retirar solo la versión 1.0.0.'),
                   "menu-install":tr('Pulsa Activar acceso desde Dolphin.'),
                   "menu-uninstall":tr('Pulsa Retirar acceso desde Dolphin.')}
            self.message.setText(names.get(requested,self.message.text()))

    def reload(self):
        try:
            self.state=installer.status()
            s=self.state
            self.installed_badge.setText(tr('INSTALADA') if s["installed"] else tr('NO INSTALADA'))
            self.access.setText(tr('Menú KDE: ')+(tr("disponible") if s["launcher"] else tr('no instalado'))+"   ·   Dolphin: "+(tr("activo") if s["dolphin"] else tr("inactivo")))
            self.previous.setText(tr('Hay una versión anterior instalada y seguirá disponible. En Dolphin, el acceso nuevo lleva «· 1.0.0».') if s["previous"] else tr('Los datos se guardan por separado y se conservan al reinstalar.'))
            available=(self.source/"MANIFEST.sha256").is_file()
            self.install_btn.setVisible(not s["installed"])
            self.install_btn.setEnabled(available and not self.busy)
            if s["previous"]:
                self.install_btn.setText(tr('Instalar 1.0.0 conservando versiones anteriores'))
            self.open_btn.setVisible(s["installed"])
            self.open_btn.setEnabled(s["installed"] and not self.busy)
            self.remove_btn.setEnabled(s["installed"] and not self.busy)
            self.menu_btn.setEnabled(s["installed"] and not self.busy)
            self.repair_btn.setVisible(s["installed"] and not (s["launcher"] and s["dolphin"]))
            self.repair_btn.setEnabled(s["installed"] and not self.busy)
            self.menu_btn.setText(tr('Retirar acceso desde Dolphin…') if s["dolphin"] else tr('Activar acceso desde Dolphin…'))
            self.last_detail=""
            self.detail_btn.setEnabled(False)
            if not s["installed"]:
                self.message.setText(tr('Pulsa Instalar para preparar el programa y sus accesos.') if available else tr('Para volver a instalar, abre instalar.sh desde el ZIP extraído.'))
            else:
                self.message.setText(tr('Abre el editor o cambia sus accesos. Si Dolphin no muestra el menú nuevo, cierra y vuelve a abrir sus ventanas.') if s["launcher"] and s["dolphin"] else tr('Falta algún acceso. Puedes repararlo sin cambiar tus iconos, favoritos ni historial.'))
        except (ValueError,TypeError,*ERRORS) as exc:
            self.state={}
            for b in (self.install_btn,self.open_btn,self.menu_btn,self.remove_btn,self.repair_btn):
                b.setEnabled(False)
            self.installed_badge.setText(tr('REVISAR'))
            self.access.setText(tr('No se pudo verificar la instalación.'))
            self.report_error(exc)

    def report_error(self,exc):
        tip,raw=friendly_error(exc)
        if "instalación de accesos incompleta" in raw.casefold():
            tip=tr('El programa se ha copiado, pero falta algún acceso. Revisa el estado y usa Reparar accesos si está disponible.')
        elif "otro gestor" in raw.casefold():
            tip=tr('Hay otra instalación en curso. Cierra el otro gestor y vuelve a intentarlo.')
        elif "manifiesto" in raw.casefold() or "paquete" in raw.casefold():
            tip=tr('No se pudo verificar el paquete. Conserva tus datos y extrae de nuevo el ZIP original.')
        self.last_detail=detail(raw)
        self.message.setText(tip)
        self.detail_btn.setEnabled(True)

    def details(self):
        box=W.QMessageBox(self)
        box.setWindowTitle(tr('Información técnica'))
        box.setTextFormat(PLAIN);box.setText(self.last_detail)
        box.setStandardButtons(OK)
        run_dialog(box)

    def toggle_menu(self):
        if self.state.get("installed"):
            self.perform("menu-uninstall" if self.state["dolphin"] else "menu-install")

    def confirm(self,action):
        title,body={
            "install":(tr('Instalar GEOFRONT 1.0.0'),tr('Se instalará la versión 1.0.0 en tu cuenta y se añadirán sus accesos de KDE y Dolphin. Si falta GFS-PRUEBA, se creará vacía. Se conservan las versiones y datos anteriores.')),
            "uninstall":(tr('Desinstalar GEOFRONT 1.0.0'),tr('Cierra antes las demás ventanas de GEOFRONT. Se retirará únicamente el programa 1.0.0 y sus accesos. Los diseños, iconos, favoritos, historial, respaldos, carpeta de pruebas y versiones anteriores se conservan. ¿Continuar?')),
            "menu-install":(tr('Añadir acceso de Dolphin'),tr('Se añadirá el acceso «Personalizar con GEOFRONT · 1.0.0». No se aplicará ningún icono.')),
            "repair-access":(tr('Reparar accesos'),tr('Se recrearán únicamente los accesos KDE y Dolphin que falten o se devolverá el permiso de ejecución al acceso verificado. No se cambiarán carpetas ni elementos ajenos. ¿Continuar?')),
            "menu-uninstall":(tr('Retirar acceso de Dolphin'),tr('Se quitará exclusivamente el menú contextual 1.0.0. El programa y los datos permanecen.')),
        }[action]
        return W.QMessageBox.question(self,title,body,YES|NO,NO)==YES

    def perform(self,action):
        if self.busy or not self.state or (action=="install")==self.state.get("installed"):
            return False
        if not self.confirm(action):
            self.message.setText(tr('Operación cancelada. No se han realizado cambios.'))
            return False
        self.busy=True
        for b in (self.install_btn,self.open_btn,self.menu_btn,self.remove_btn,self.repair_btn,self.close_btn):
            b.setEnabled(False)
        self.message.setText(tr('Verificando archivos y accesos…'))
        W.QApplication.processEvents(enum(C.QEventLoop,"ProcessEventsFlag","ExcludeUserInputEvents"))
        try:
            commands={"install":lambda:installer.install(self.source),"uninstall":installer.uninstall,
                      "menu-install":installer.menu_install,"menu-uninstall":installer.menu_uninstall,"repair-access":installer.repair_access}
            result=commands[action]()
        except (ValueError,TypeError,*ERRORS) as exc:
            self.busy=False
            self.close_btn.setEnabled(True)
            self.reload()
            self.report_error(exc)
            return False
        self.busy=False
        self.close_btn.setEnabled(True)
        self.reload()
        self.last_detail=detail(result)
        self.detail_btn.setEnabled(True)
        self.message.setText({"install":tr('Instalación completada. Ya puedes abrir Folder Studio.'),
                              "uninstall":detail(result).splitlines()[0],
                              "menu-install":tr('Acceso de Dolphin instalado. Reabre Dolphin si no aparece.'),
                              "repair-access":tr('Accesos comprobados. Reabre Dolphin si es necesario.'),
                              "menu-uninstall":tr('Acceso de Dolphin retirado. No se han cambiado tus iconos.')}[action])
        return True

    def reject(self):
        if not self.busy:
            super().reject()

    def closeEvent(self,event):
        if self.busy:
            event.ignore()
        else:
            super().closeEvent(event)

    def open_program(self):
        if not self.state.get("installed"):
            return
        try:
            root,program,_=installer.paths()
            installer.verify_program(root,program)
            subprocess.Popen([str(program/"iniciar.sh")],cwd=str(program),start_new_session=True)
            self.accept()
        except (ValueError,*ERRORS) as exc:
            self.report_error(exc)

def main(argv=None):
    initialize()
    parser=argparse.ArgumentParser(description=tr('Gestor gráfico GEOFRONT, sin sudo'))
    parser.add_argument("--accion",choices=("install","uninstall","menu-install","menu-uninstall","repair-access"))
    args=parser.parse_args(argv)
    app=W.QApplication([sys.argv[0]])
    configure_qt_language(app)
    app.setApplicationName("geofront-setup")
    app.setApplicationDisplayName(tr('GEOFRONT · Gestor de instalación'))
    app.setWindowIcon(G.QIcon(str(APP_ICON)))
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    if os.geteuid()==0:
        W.QMessageBox.critical(None,tr('Sin administrador'),tr('Abre el gestor desde tu cuenta normal. No uses sudo ni root.'))
        return 1
    window=SetupWindow(requested=args.accion)
    window.show()
    return run_app(app)
