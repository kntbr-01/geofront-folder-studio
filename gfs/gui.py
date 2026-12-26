"""Interfaz de escritorio de laboratorio. Toda modificación pasa por Studio."""
from __future__ import annotations
from .i18n import tr, detail, initialize, language, preference, save_preference, scope_label

import argparse
import sys
import subprocess
from dataclasses import replace
from pathlib import Path

from . import __version__
from .designs import Design, SHAPES, SYMBOLS, PALETTE, color_value
from .icons import design_asset, IconAsset
from .qt_compat import QtCore as C, QtGui as G, QtWidgets as W, QtSvg as S, BINDING, enum, run_dialog, run_app, configure_qt_language
from .ui_controller import Studio, ERRORS
from .profile import Profile
from .context_menu import selection as dolphin_selection
from .dolphin import refresh
from .ux_messages import friendly_error, count_text

APP_ICON=Path(__file__).absolute().parent.parent/"assets"/"geofront-app.svg"

Qt = C.Qt
CENTER = enum(Qt, "AlignmentFlag", "AlignCenter")
TOP = enum(Qt, "AlignmentFlag", "AlignTop")
USER = enum(Qt, "ItemDataRole", "UserRole")
PLAIN = enum(Qt, "TextFormat", "PlainText")
CHECKED = enum(Qt, "CheckState", "Checked")
UNCHECKED = enum(Qt, "CheckState", "Unchecked")
MULTIPLE = enum(W.QAbstractItemView, "SelectionMode", "MultiSelection")
EXTENDED = enum(W.QAbstractItemView, "SelectionMode", "ExtendedSelection")
NOEDIT = enum(W.QAbstractItemView, "EditTrigger", "NoEditTriggers")
ACCEPTED = enum(W.QDialog, "DialogCode", "Accepted")
YES = enum(W.QMessageBox, "StandardButton", "Yes")
NO = enum(W.QMessageBox, "StandardButton", "No")
OK = enum(W.QMessageBox, "StandardButton", "Ok")

STYLE = """
QWidget { background: #15181b; color: #e7e9e9; font-size: 13px; }
QFrame#panel { background: #202428; border: 1px solid #343a40; border-radius: 12px; }
QFrame#panel QLabel, QFrame#panel QCheckBox { background: transparent; }
QFrame#panel QLabel#badge { background: #30291f; }
QFrame#panel QLabel#empty { background: #191d20; }
QLabel#brand { font-size: 22px; font-weight: 750; color: #e7ad50; }
QLabel#heading { font-size: 16px; font-weight: 700; color: #f0f1f1; }
QLabel#step { font-size: 11px; font-weight: 700; color: #e7ad50; }
QLabel#previewName { font-size: 15px; font-weight: 700; color: #e7e9e9; }
QLabel#section { font-size: 13px; font-weight: 700; color: #c9cfd2; }
QLabel#empty { color: #b6bec3; background: #191d20; border: 1px dashed #46515a; border-radius: 8px; padding: 10px; }
QPushButton#subtle { background: #202428; color: #c8d0d5; border-color: #363e44; }
QLabel#success { color: #9bd5ae; background: #203529; border: 1px solid #41624b; padding: 8px; border-radius: 7px; }
QLabel#error { color: #ffb6ad; background: #382624; border: 1px solid #6f4841; padding: 8px; border-radius: 7px; }
QLabel#muted { color: #aab3b9; font-size: 12px; }
QLabel#badge { color: #e7ad50; background: #30291f; border: 1px solid #695332; border-radius: 6px; padding: 6px 10px; }
QLabel#status { color: #cbd1d5; background: #1d2226; border: 1px solid #343a40; border-radius: 6px; padding: 9px; }
QPushButton, QToolButton { background: #2a3035; border: 1px solid #414a51; border-radius: 7px; padding: 7px 10px; color: #e7e9e9; }
QPushButton:hover, QToolButton:hover { border-color: #e7ad50; background: #34383b; }
QPushButton:checked, QToolButton:checked { border: 2px solid #e7ad50; background: #3a3225; color: #ffcd80; }
QPushButton:focus, QToolButton:focus, QLineEdit:focus, QListWidget:focus, QTreeWidget:focus { border: 2px solid #e7ad50; }
QPushButton#primary, QFrame#panel QPushButton#primary { background: #e7ad50; border: 1px solid #e7ad50; color: #1a1b1b; font-weight: 700; padding: 11px 22px; }
QPushButton#primary:hover, QFrame#panel QPushButton#primary:hover { background: #f4c577; }
QPushButton:disabled, QToolButton:disabled, QPushButton#primary:disabled, QFrame#panel QPushButton#primary:disabled { background: #25292c; color: #788087; border-color: #343a40; }
QLineEdit, QComboBox, QListWidget, QTreeWidget, QTableWidget, QPlainTextEdit { background: #181c20; border: 1px solid #41484d; border-radius: 6px; padding: 5px; selection-background-color: #72542d; selection-color: white; }
QHeaderView::section { background: #2a3035; padding: 5px; border: 0; color: #e7e9e9; }
QListWidget::item { padding: 6px; }
QTreeWidget::item { padding: 4px; }
QScrollArea { border: none; background: transparent; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { width: 10px; background: #191d20; }
QScrollBar::handle:vertical { background: #475158; border-radius: 4px; min-height: 28px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QToolButton { font-size: 12px; }
QToolTip { color: #e7e9e9; background: #30363b; border: 1px solid #695332; }

QGroupBox { font-weight: 700; }
"""

def label(text, kind=None, wrap=False):
    obj = W.QLabel(text)
    obj.setTextFormat(PLAIN)
    if kind:
        obj.setObjectName(kind)
    obj.setWordWrap(wrap)
    return obj


def button(text, fn=None, primary=False):
    b = W.QPushButton(text)
    if primary:
        b.setObjectName("primary")
    if fn:
        b.clicked.connect(fn)
    return b


def panel():
    frame = W.QFrame()
    frame.setObjectName("panel")
    layout = W.QVBoxLayout(frame)
    layout.setContentsMargins(12, 12, 12, 12)
    layout.setSpacing(7)
    return frame, layout


def pixmap(asset: IconAsset, size: int):
    # Recibir solo activos ya normalizados por el motor 0.0.3.
    result = G.QPixmap(size, size)
    result.fill(enum(Qt, "GlobalColor", "transparent"))
    painter = G.QPainter(result)
    try:
        # Preservar proporciones tanto en SVG como PNG.
        ratio = min(size / asset.width, size / asset.height)
        width, height = asset.width * ratio, asset.height * ratio
        rect = C.QRectF((size-width)/2, (size-height)/2, width, height)
        if asset.extension == "svg":
            renderer = S.QSvgRenderer(C.QByteArray(asset.data))
            if not renderer.isValid():
                raise ValueError("Qt no puede representar este SVG.")
            renderer.render(painter, rect)
        else:
            image = G.QImage.fromData(asset.data, "PNG")
            if image.isNull():
                raise ValueError("Qt no puede representar este PNG.")
            painter.setRenderHint(enum(G.QPainter, "RenderHint", "SmoothPixmapTransform"))
            painter.drawImage(rect, image)
    finally:
        painter.end()
    return result


class FolderDialog(W.QDialog):
    def __init__(self, studio, parent=None):
        super().__init__(parent)
        self.studio = studio
        self.setWindowTitle(tr('Seleccionar carpetas · Modo normal') if studio.scope=="beta" else tr('Seleccionar carpetas de prueba'))
        self.resize(620, 480)
        layout = W.QVBoxLayout(self)
        layout.addWidget(label(str(studio.root), "badge", True))
        layout.addWidget(label(tr('Haz clic en cada carpeta para marcarla o desmarcarla. Despliega las flechas para explorar subcarpetas. Solo se personalizan las carpetas seleccionadas.'), "muted", True))
        self.tree = W.QTreeWidget()
        self.tree.setHeaderLabels([tr('Carpetas permitidas')])
        self.tree.setSelectionMode(MULTIPLE)
        layout.addWidget(self.tree, 1)
        self.notice = label("", "muted", True)
        layout.addWidget(self.notice)
        row = W.QHBoxLayout()
        row.addStretch()
        row.addWidget(button(tr('Cancelar'), self.reject))
        self.add_button=button(tr('Añadir selección'), self.accept, True)
        self.add_button.setEnabled(False)
        row.addWidget(self.add_button)
        layout.addLayout(row)
        top = W.QTreeWidgetItem([studio.root.name])
        top.setData(0, USER, ".")
        self.tree.addTopLevelItem(top)
        if studio.scope=="beta":
            top.setFlags(top.flags() & ~enum(Qt,"ItemFlag","ItemIsSelectable"))
        self.populate(top)
        top.setExpanded(True)
        self.tree.itemExpanded.connect(self.populate)
        self.tree.itemSelectionChanged.connect(self.update_selection)
        self.update_selection()

    def update_selection(self):
        n=len(self.selected())
        self.add_button.setEnabled(bool(n))
        self.add_button.setText(tr('Añadir {0} carpeta(s)', n) if n else tr('Añadir selección'))

    def populate(self, item):
        rel = item.data(0, USER)
        if rel is None or item.data(0, USER+1):
            return
        try:
            children = self.studio.children(rel)
        except ERRORS as exc:
            tip,raw=friendly_error(exc); raw=detail(raw)
            self.notice.setText(f"{tip} ({raw})")
            return
        item.takeChildren()
        for relative in children:
            child = W.QTreeWidgetItem([Path(relative).name])
            child.setData(0, USER, relative)
            if self.studio.scope=="beta" and not self.studio.engine.can_select(relative):
                child.setFlags(child.flags() & ~enum(Qt,"ItemFlag","ItemIsSelectable"))
                child.setToolTip(0,tr('Solo navegación: esta carpeta no cumple los permisos o límites de destino.'))
            child.setChildIndicatorPolicy(enum(W.QTreeWidgetItem, "ChildIndicatorPolicy", "ShowIndicator"))
            item.addChild(child)
        item.setData(0, USER+1, True)

    def selected(self):
        return [i.data(0, USER) for i in self.tree.selectedItems()]


class DetailDialog(W.QDialog):
    def __init__(self, title, lead, content, parent=None, confirm=False, *, asset=None, summary=None, technical=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(700, 420)
        layout = W.QVBoxLayout(self)
        layout.addWidget(label(lead, "heading", True))
        if summary or asset:
            context=W.QHBoxLayout()
            if asset:
                thumb=W.QLabel()
                thumb.setPixmap(pixmap(asset,84))
                context.addWidget(thumb)
            if summary:
                context.addWidget(label(summary, "muted", True),1)
            layout.addLayout(context)
        details = W.QPlainTextEdit()
        details.setReadOnly(True)
        details.setPlainText(content)
        layout.addWidget(details, 1)
        if technical:
            tech=W.QPlainTextEdit()
            tech.setPlainText(technical)
            tech.setReadOnly(True)
            tech.setMaximumHeight(110)
            tech.hide()
            reveal=W.QCheckBox(tr('Mostrar información técnica'))
            reveal.toggled.connect(tech.setVisible)
            layout.addWidget(reveal)
            layout.addWidget(tech)
        row = W.QHBoxLayout()
        row.addStretch()
        if confirm:
            cancel = button(tr('Cancelar'), self.reject)
            cancel.setDefault(True)
            row.addWidget(cancel)
            action = button(tr('Confirmar cambios'), self.accept, True)
            action.setAutoDefault(False)
            row.addWidget(action)
        else:
            row.addWidget(button(tr('Cerrar'), self.accept, True))
        layout.addLayout(row)


PHASES = {"Pending":"Pendiente", "Applied":"Aplicado", "Restored":"Restaurado",
          "Aborted":"Abortado", "Conflict":"Conflicto"}

class HistoryDialog(W.QDialog):
    def __init__(self, studio, parent=None):
        super().__init__(parent)
        self.studio = studio
        self.setWindowTitle(tr('Historial GEOFRONT · Modos de prueba y normal'))
        self.resize(1050, 450)
        layout = W.QVBoxLayout(self)
        layout.addWidget(label(tr('Operaciones registradas · incluidas las versiones anteriores'), "heading", True))
        self.table = W.QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels([tr('Fecha local'), tr('Modo'), tr('Operación'), tr('Ruta absoluta'), tr('Estado'), tr('Ubicación'), "ID"])
        self.table.setEditTriggers(NOEDIT)
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)
        self.notice = label("", "muted", True)
        layout.addWidget(self.notice)
        row = W.QHBoxLayout()
        row.addWidget(button(tr('Actualizar'), self.refresh))
        self.recover_button = button(tr('Revisar pendientes · modo actual'), self.recover)
        row.addWidget(self.recover_button)
        row.addStretch()
        row.addWidget(button(tr('Cerrar'), self.accept, True))
        layout.addLayout(row)
        self.refresh()

    def refresh(self):
        try:
            rows,warnings = self.studio.all_history()
        except ERRORS as exc:
            self.notice.setText(tr('No se ha podido leer el historial: {0}', detail(exc)))
            self.recover_button.setEnabled(False)
            return
        self.table.setRowCount(len(rows))
        for i, op in enumerate(reversed(rows)):
            dt = C.QDateTime.fromString(op["time"], enum(Qt, "DateFormat", "ISODate"))
            date = dt.toLocalTime().toString("dd/MM/yyyy HH:mm:ss") if dt.isValid() else op["time"]
            for j, value in enumerate([date,scope_label(op["scope"]),tr('Aplicar') if op["kind"]=="apply" else tr('Restaurar'),
                                      op["folder"],tr(PHASES.get(op["phase"],op["phase"])),tr(op["location"]),op["id"][:8]]):
                item=W.QTableWidgetItem(value)
                item.setToolTip(value)
                self.table.setItem(i,j,item)
        self.table.resizeColumnsToContents()
        mode="Beta" if self.studio.scope=="beta" else "Laboratorio"
        pending=any(op["phase"] in ("Pending","Conflict") and op["scope"]==mode for op in rows)
        self.recover_button.setEnabled(pending)
        self.notice.setText(tr('{0} operaciones · modo actual {1}. ', len(rows), scope_label(mode))+(tr('Hay pendientes/conflictos en este modo.') if pending else tr('Sin pendientes en este modo.'))+(" · "+" · ".join(map(detail,warnings)) if warnings else ""))

    def recover(self):
        if W.QMessageBox.question(self, tr('Revisar operaciones'), tr('¿Reconciliar el historial? No se reescribirá .directory. Solo se revisarán estados y temporales del motor.'), YES|NO, NO) != YES:
            return
        try:
            results = self.studio.recover(confirmed=True)
            content = "\n".join(f"{r['folder']} · {tr(PHASES.get(r['status'], r['status']))} {detail(r.get('error',''))}" for r in results)
            content += "\n"+"\n".join(map(detail,self.studio.take_warnings()))
            run_dialog(DetailDialog(tr('Recuperación'), tr('Resultado de la revisión'), content or tr('No había operaciones pendientes.'), self))
        except ERRORS as exc:
            W.QMessageBox.warning(self, tr('Error de recuperación'), detail(exc))
        self.refresh()


BETA_WARNING=('Has elegido carpetas de tu cuenta fuera de GFS-PRUEBA. ¿Activar el modo normal solo para esta sesión?\n\nTodavía no se cambiará ningún icono. Usa únicamente carpetas de prueba; solo se personalizan las seleccionadas, no sus subcarpetas. Los enlaces, unidades externas y carpetas del sistema siguen excluidos. No muevas las carpetas durante una operación.')

class LibraryDialog(W.QDialog):
    def __init__(self,profile,parent=None):
        super().__init__(parent)
        self.profile=profile
        self.chosen_key=None
        self.setWindowTitle(tr('Biblioteca y favoritos'))
        self.resize(730,480)
        layout=W.QVBoxLayout(self)
        self.filter=W.QCheckBox(tr('Solo favoritos'))
        layout.addWidget(self.filter)
        self.search=W.QLineEdit()
        self.search.setPlaceholderText(tr('Buscar por nombre…'))
        self.search.setAccessibleName(tr('Buscar en la biblioteca'))
        layout.addWidget(self.search)
        content=W.QHBoxLayout()
        self.listing=W.QListWidget()
        content.addWidget(self.listing,2)
        preview,body=panel()
        self.thumb=W.QLabel()
        self.thumb.setAlignment(CENTER); self.thumb.setMinimumHeight(155)
        body.addWidget(self.thumb)
        self.resource_name=label(tr('Selecciona un recurso'),"heading",True)
        body.addWidget(self.resource_name)
        body.addStretch()
        content.addWidget(preview,1)
        layout.addLayout(content,1)
        self.notice=label("", "muted",True)
        layout.addWidget(self.notice)
        row=W.QHBoxLayout()
        self.favorite=button(tr('Marcar favorito'),self.toggle)
        row.addWidget(self.favorite)
        row.addStretch()
        row.addWidget(button(tr('Cerrar'),self.reject))
        self.use=button(tr('Usar selección'),self.choose,True)
        row.addWidget(self.use)
        layout.addLayout(row)
        self.filter.toggled.connect(lambda _:self.reload())
        self.search.textChanged.connect(lambda _:self.reload())
        self.listing.currentItemChanged.connect(self.update_buttons)
        self.listing.itemDoubleClicked.connect(lambda _:self.choose())
        self.reload()

    def reload(self,key=None):
        try:
            rows=self.profile.library_entries(favorites_only=self.filter.isChecked())
            rows.sort(key=lambda pair:(not pair[1]["favorite"],not pair[1]["named"],pair[1]["name"].casefold()))
            current=self.listing.currentItem()
            key=key or (current.data(USER) if current else None)
            self.listing.clear()
            for item_id,entry in rows:
                if self.search.text().casefold() not in entry["name"].casefold():
                    continue
                prefix="★  " if entry["favorite"] else "     "
                kind=(tr('Diseño') if entry.get("design") else tr('Icono'))+(tr(' guardado') if entry["named"] else tr(' de biblioteca'))
                item=W.QListWidgetItem(prefix+entry["name"]+"  ·  "+kind)
                item.setData(USER,item_id)
                item.setData(USER+1,entry["favorite"])
                self.listing.addItem(item)
                if item_id==key:
                    self.listing.setCurrentItem(item)
            if not self.listing.currentItem() and self.listing.count():
                self.listing.setCurrentRow(0)
            self.notice.setText(tr('{0} recursos · no se cambia ningún icono.', self.listing.count()) if self.listing.count() else tr('Sin resultados. Cambia la búsqueda o el filtro.'))
        except (ValueError,*ERRORS) as exc:
            self.listing.clear()
            self.notice.setText(tr('Biblioteca no disponible: ')+detail(exc))
        self.update_buttons()

    def update_buttons(self,*_):
        item=self.listing.currentItem()
        self.favorite.setEnabled(item is not None)
        self.use.setEnabled(item is not None)
        self.favorite.setText(tr('Quitar favorito') if item and item.data(USER+1) else tr('Marcar favorito'))
        self.thumb.clear()
        if item is None:
            self.resource_name.setText(tr('Sin selección'))
            return
        try:
            asset,name,_=self.profile.load_library(item.data(USER))
            self.thumb.setPixmap(pixmap(asset,136))
            self.resource_name.setText(name)
        except (ValueError,*ERRORS) as exc:
            self.resource_name.setText(tr('Recurso no disponible'))
            self.notice.setText(friendly_error(exc)[0])
            self.use.setEnabled(False)

    def toggle(self):
        item=self.listing.currentItem()
        if item is None:
            return
        key=item.data(USER)
        try:
            self.profile.set_favorite(key,not item.data(USER+1))
            self.reload(key)
        except (ValueError,*ERRORS) as exc:
            self.notice.setText(tr('No se pudo actualizar el favorito: ')+detail(exc))

    def choose(self):
        item=self.listing.currentItem()
        if item is not None and self.use.isEnabled():
            self.chosen_key=item.data(USER)
            self.accept()

class MainWindow(W.QMainWindow):
    def __init__(self, studio, *, contextual=False):
        super().__init__()
        self.studio = studio
        self.contextual = contextual
        self.setWindowTitle(f"GEOFRONT Folder Studio · {__version__}")
        self.setWindowIcon(G.QIcon(str(APP_ICON)))
        self.resize(1250, 805)
        self.setMinimumSize(780, 560)
        self.build_ui()

    def build_ui(self, *, rebuilding=False):
        studio=self.studio
        central=W.QWidget()
        self.setCentralWidget(central)
        page=W.QVBoxLayout(central)
        page.setContentsMargins(16, 12, 16, 12)
        page.setSpacing(10)
        head=W.QHBoxLayout()
        brand=W.QVBoxLayout()
        brand.addWidget(label("GEOFRONT / Folder Studio","brand"))
        brand.addWidget(label(tr('Personaliza tus carpetas · {0}', __version__),"muted"))
        head.addLayout(brand,1)
        self.scope_label=label(tr('MODO DE PRUEBA'),"badge")
        head.addWidget(self.scope_label)
        self.scope_button=button(tr('Activar modo normal…'),self.switch_mode)
        head.addWidget(self.scope_button)
        head.addWidget(button(tr('Historial'),self.open_history))
        head.addWidget(button(tr('Ajustes'),self.open_settings))
        head.addWidget(button(tr('Ayuda'),self.open_help))
        page.addLayout(head)
        area=W.QScrollArea()
        area.setWidgetResizable(True)
        scroll=W.QWidget()
        columns=W.QHBoxLayout(scroll)
        columns.setContentsMargins(0,0,0,0)
        columns.setSpacing(10)
        area.setWidget(scroll)
        page.addWidget(area,1)
        # 1. Destino: siempre a la vista, incluso con un icono importado.
        left,lt=panel()
        left.setMinimumWidth(240)
        lt.addWidget(label(tr('1 · CARPETAS'),"step"))
        lt.addWidget(label(tr('Elige las carpetas'),"heading"))
        self.root_label=label(self.display_root(),"muted",True)
        self.root_label.setToolTip(str(studio.root))
        lt.addWidget(self.root_label)
        self.add_button=button(tr('＋ Añadir carpetas…'),self.add_folders)
        lt.addWidget(self.add_button)
        self.targets=W.QListWidget()
        self.targets.setSelectionMode(EXTENDED)
        self.targets.setMinimumHeight(120)
        self.targets.setMaximumHeight(238)
        self.targets.itemChanged.connect(self.update_actions)
        lt.addWidget(self.targets,1)
        self.empty_hint=label(tr('No hay destinos. Añade carpetas aquí o abre GEOFRONT desde Dolphin.'),"empty",True)
        lt.addWidget(self.empty_hint)
        self.count=label("","section",True)
        lt.addWidget(self.count)
        row=W.QHBoxLayout()
        self.all_button=button(tr('Marcar todas'),lambda:self.mark_all(True))
        self.clear_button=button(tr('Vaciar lista'),self.clear_targets)
        row.addWidget(self.all_button);row.addWidget(self.clear_button)
        lt.addLayout(row)
        lt.addWidget(button(tr('Quitar filas elegidas'),self.remove_folders))
        lt.addWidget(label(tr('Solo se cambia el icono de las carpetas marcadas, nunca sus archivos ni subcarpetas.'),"muted",True))
        self.refresh_check=W.QCheckBox(tr('Actualizar vista de Dolphin'))
        self.refresh_check.setChecked(studio.auto_refresh)
        self.refresh_check.toggled.connect(lambda checked:setattr(studio,"auto_refresh",checked))
        lt.addWidget(self.refresh_check)
        lt.addStretch()
        columns.addWidget(left,3)
        # 2. Un panel único para forma, color y símbolo.
        editor,ed=panel()
        editor.setMinimumWidth(376)
        ed.addWidget(label(tr('2 · DISEÑO'),"step"))
        ed.addWidget(label(tr('Personaliza el icono'),"heading"))
        ed.addWidget(label(tr('Forma'),"section"))
        self.shape_buttons={}
        self.shape_group=W.QButtonGroup(self)
        shape_grid=W.QGridLayout()
        shape_grid.setSpacing(5)
        for i,(key,shape) in enumerate(SHAPES.items()):
            tile=W.QToolButton()
            tile.setText(tr(shape[0]));tile.setCheckable(True)
            tile.setToolButtonStyle(enum(Qt,"ToolButtonStyle","ToolButtonTextUnderIcon"))
            tile.setIconSize(C.QSize(39,39))
            tile.setMinimumSize(75,61)
            tile.setSizePolicy(enum(W.QSizePolicy,"Policy","Expanding"),enum(W.QSizePolicy,"Policy","Fixed"))
            tile.setStyleSheet("QToolButton { padding: 2px 3px; }")
            tile.clicked.connect(lambda _checked=False,k=key:self.edit_design(shape=k))
            self.shape_group.addButton(tile);self.shape_buttons[key]=tile
            shape_grid.addWidget(tile,i//4,i%4)
        ed.addLayout(shape_grid)
        ed.addWidget(label(tr('Color de carpeta'),"section"))
        swatches=W.QGridLayout();swatches.setSpacing(5)
        self.swatch_buttons={};self.swatch_group=W.QButtonGroup(self)
        for i,(name,value) in enumerate(PALETTE.items()):
            sw=W.QPushButton();sw.setMinimumSize(31,27);sw.setMaximumHeight(28)
            sw.setCheckable(True);sw.setToolTip(f"{tr(name.capitalize())} · {value}")
            sw.setAccessibleName(tr(name.capitalize()))
            sw.setStyleSheet(f"QPushButton {{ background: {value}; border: 2px solid #43484c; border-radius: 6px; padding: 0; }} QPushButton:checked {{ border: 3px solid #ffffff; }}")
            sw.clicked.connect(lambda _checked=False,c=value:self.edit_design(color=c))
            self.swatch_group.addButton(sw);self.swatch_buttons[name]=sw
            swatches.addWidget(sw,i//6,i%6)
        ed.addLayout(swatches)
        cr=W.QHBoxLayout()
        self.hex=W.QLineEdit();self.hex.setMaxLength(7);self.hex.setPlaceholderText("#RRGGBB")
        self.hex.setAccessibleName(tr('Color hexadecimal de carpeta'))
        self.hex.editingFinished.connect(self.custom_hex)
        cr.addWidget(self.hex,1);cr.addWidget(button(tr('Otro color…'),self.color_dialog))
        ed.addLayout(cr)
        ed.addWidget(label(tr('Símbolo'),"section"))
        self.symbol_buttons={};self.symbol_group=W.QButtonGroup(self)
        symbols=W.QGridLayout();symbols.setSpacing(5)
        for i,(key,(name,_)) in enumerate(SYMBOLS.items()):
            tile=W.QToolButton()
            tile.setText(tr(name));tile.setToolTip(tr(name));tile.setAccessibleName(tr('Símbolo {0}', tr(name)))
            tile.setCheckable(True)
            tile.setToolButtonStyle(enum(Qt,"ToolButtonStyle","ToolButtonTextUnderIcon"))
            tile.setIconSize(C.QSize(23,23));tile.setMinimumHeight(45)
            tile.setStyleSheet("QToolButton { padding: 2px 3px; }")
            tile.setSizePolicy(enum(W.QSizePolicy,"Policy","Expanding"),enum(W.QSizePolicy,"Policy","Fixed"))
            tile.clicked.connect(lambda _checked=False,k=key:self.edit_design(symbol=k))
            self.symbol_group.addButton(tile);self.symbol_buttons[key]=tile
            symbols.addWidget(tile,i//4,i%4)
        ed.addLayout(symbols)
        inkrow=W.QHBoxLayout()
        inkrow.addWidget(label(tr('Color del símbolo'),"muted"))
        self.ink=W.QComboBox()
        for name,value in [(tr('Automático'),"auto"),(tr('Claro'),"#FFFFFF"),(tr('Oscuro'),"#171B20"),(tr('Personalizado…'),"custom")]:
            self.ink.addItem(name,value)
        self.ink.activated.connect(self.change_ink)
        inkrow.addWidget(self.ink,1);ed.addLayout(inkrow)
        ed.addStretch()
        columns.addWidget(editor,5)
        # 3. La vista previa muestra el diseño que realmente se aplicará.
        right,rt=panel();right.setMinimumWidth(302)
        rt.addWidget(label(tr('3 · VISTA PREVIA'),"step"))
        rt.addWidget(label(tr('Así quedará'),"heading"))
        if studio.profile is not None:
            rt.addWidget(button(tr('Biblioteca y favoritos…'),self.open_library))
        rt.addWidget(button(tr('Importar SVG, PNG o ICO…'),self.choose_icon))
        self.preview=W.QLabel();self.preview.setAlignment(CENTER);self.preview.setMinimumHeight(156)
        self.preview.setStyleSheet("background: #171b1f; border: 1px solid #363d43; border-radius: 9px;")
        rt.addWidget(self.preview)
        size_layout=W.QGridLayout()
        self.previews={}
        size_layout.setSpacing(3)
        for i,size in enumerate((16,32,48,64,96)):
            p=W.QLabel();p.setAlignment(CENTER);p.setFixedHeight(97)
            size_layout.addWidget(p,0,i)
            t=label(str(size),"muted");t.setAlignment(CENTER);t.setToolTip(f"{size} px")
            size_layout.addWidget(t,1,i)
            self.previews[size]=p
        rt.addLayout(size_layout)
        self.mode=label("","badge",True);rt.addWidget(self.mode)
        
        self.design_button=button(tr('Volver al diseño'),lambda:self.edit_design())
        rt.addWidget(self.design_button)
        if studio.profile is not None:
            rt.addWidget(button(tr('Guardar con nombre…'),self.save_current))
        rt.addStretch()
        columns.addWidget(right,3)
        foot=W.QHBoxLayout()
        self.status=label(tr('Vista previa. Nada se ha aplicado.'),"status",True)
        foot.addWidget(self.status,1)
        self.restore_button=button(tr('Restaurar original…'),lambda:self.perform("restore"))
        foot.addWidget(self.restore_button)
        self.apply_button=button(tr('Aplicar icono…'),lambda:self.perform("apply"),True)
        foot.addWidget(self.apply_button)
        page.addLayout(foot)
        if rebuilding:
            self.scope_label.setText(tr("MODO NORMAL") if studio.scope=="beta" else tr("MODO DE PRUEBA"))
            self.scope_button.setText(tr("Volver al modo de prueba") if studio.scope=="beta" else tr("Activar modo normal…"))
            self.update_actions()
        elif studio.scope=="lab" and not self.contextual:
            self.append_targets(["."])
        else:
            self.update_scope_ui()
        self.refresh_design()
        if studio.warnings:
            self.status.setText(tr('Aviso de datos persistentes: ') + " · ".join(map(detail,studio.take_warnings())))

    def open_settings(self):
        dlg=W.QDialog(self)
        dlg.setWindowTitle(tr("Ajustes"))
        dlg.resize(480, 200)
        layout=W.QVBoxLayout(dlg)
        layout.addWidget(label(tr("Idioma"),"heading"))
        layout.addWidget(label(tr("Elige el idioma de GEOFRONT. Los menús de KDE y Dolphin siguen el idioma de KDE."),"muted",True))
        combo=W.QComboBox()
        for value,title in (("auto",tr("Automático")),("es","Español"),("en","English")):
            combo.addItem(title,value)
        combo.setCurrentIndex(combo.findData(preference()))
        layout.addWidget(combo)
        row=W.QHBoxLayout();row.addStretch()
        row.addWidget(button(tr("Cancelar"),dlg.reject))
        row.addWidget(button(tr("Guardar"),dlg.accept,True))
        layout.addLayout(row)
        if run_dialog(dlg)==ACCEPTED:
            self.change_language(combo.currentData())

    def change_language(self,value):
        if value==preference():
            return True
        old_language=language()
        try:
            save_preference(value)
        except (ValueError,*ERRORS) as exc:
            self.alert(tr("No se pudo guardar el idioma"),exc)
            return False
        if language()!=old_language:
            entries=[(self.targets.item(i).data(USER),self.targets.item(i).data(USER+1),
                      self.targets.item(i).checkState(),self.targets.item(i).isSelected())
                     for i in range(self.targets.count())]
            configure_qt_language(W.QApplication.instance())
            # Retain exact revisions. Never reselect or refresh a destination implicitly.
            self.targets.blockSignals(True)
            self.build_ui(rebuilding=True)
            for rel,revision,checked,selected in entries:
                self._append_entry(rel,revision)
                item=self.targets.item(self.targets.count()-1)
                item.setCheckState(checked);item.setSelected(selected)
            self.update_actions()
        self.status.setText(tr("Idioma guardado. No se ha aplicado ningún cambio a las carpetas."))
        return True

    def display_root(self):
        p=self.studio.root
        home=Path.home()
        if self.studio.scope=="beta":
            return tr('Carpetas dentro de tu cuenta (~)')
        return "~/" + str(p.relative_to(home)) if p.is_relative_to(home) else str(p)

    def mark_all(self, checked=True):
        for i in range(self.targets.count()):
            self.targets.item(i).setCheckState(CHECKED if checked else UNCHECKED)
        self.update_actions()

    def clear_targets(self):
        self.targets.clear()
        self.update_actions()
        self.status.setText(tr('Lista vacía. No se ha modificado ninguna carpeta.'))

    def open_help(self):
        dlg=W.QDialog(self)
        dlg.setWindowTitle(tr('Ayuda · GEOFRONT'))
        dlg.resize(600,490)
        layout=W.QVBoxLayout(dlg)
        layout.addWidget(label(tr('Personaliza tus carpetas en tres pasos'),"heading",True))
        layout.addWidget(label(tr('1. Añade carpetas de prueba o selecciónalas desde Dolphin. Marca las que quieras cambiar.\n\n2. Elige forma, color y símbolo, importa un icono propio o carga un favorito. Comprueba la vista previa.\n\n3. Pulsa Aplicar icono y revisa las rutas antes de confirmar. Restaurar original recupera el icono que tenía antes de GEOFRONT.'),"",True))
        layout.addWidget(label(tr('Modo de prueba: GFS-PRUEBA. Modo normal: carpetas concretas de tu cuenta, después de aceptar el aviso. No se admiten recursos de red, montajes externos ni enlaces. Si hay un conflicto, no fuerces el cambio: revisa Historial. Si el icono no se ve actualizado, pulsa F5 en Dolphin.'),"muted",True))
        layout.addStretch()
        row=W.QHBoxLayout()
        row.addWidget(button(tr('Gestionar instalación…'),lambda:self.open_setup(dlg)))
        row.addStretch();row.addWidget(button(tr('Cerrar'),dlg.accept,True))
        layout.addLayout(row)
        run_dialog(dlg)

    def open_setup(self,dialog=None):
        if W.QMessageBox.question(self,tr('Gestionar instalación'),tr('Se cerrará el editor antes de abrir el gestor. ¿Continuar?'),YES|NO,NO)!=YES:
            return
        try:
            subprocess.Popen([sys.executable,"-B",str(APP_ICON.parent.parent/"setup_gui.py")],
                             cwd=str(APP_ICON.parent.parent),start_new_session=True)
            if dialog is not None:
                dialog.accept()
            self.close()
        except OSError as exc:
            self.alert(tr('No se pudo abrir el gestor'),exc)

    def update_scope_ui(self):
        is_beta=self.studio.scope=="beta"
        self.scope_label.setText(tr('MODO NORMAL') if is_beta else tr('MODO DE PRUEBA'))
        self.scope_button.setText(tr('Volver al modo de prueba') if is_beta else tr('Activar modo normal…'))
        self.root_label.setText(self.display_root())
        self.root_label.setToolTip(str(self.studio.root))
        self.targets.clear()
        if not is_beta and not self.contextual:
            self.append_targets(["."])
        self.update_actions()

    def switch_mode(self):
        if self.studio.scope=="beta":
            self.studio.switch_mode("lab")
            self.update_scope_ui()
            self.status.setText(tr('Modo de prueba. Se ha descartado la selección del modo normal.'))
            return
        message=tr(BETA_WARNING)
        if W.QMessageBox.question(self,tr('Activar modo normal'),message,YES|NO,NO)!=YES:
            return
        try:
            self.studio.switch_mode("beta",confirmed=True)
            self.update_scope_ui()
            self.status.setText(tr('Modo normal activo. Añade carpetas de prueba; se admiten archivos y subcarpetas.'))
        except ERRORS as exc:
            self.alert(tr('Modo normal no disponible'),exc)

    def load_dolphin(self,arguments):
        self.targets.clear()
        self.update_actions()
        try:
            request=dolphin_selection(arguments,self.studio.lab_engine.root)
            if request.scope=="beta" and W.QMessageBox.question(self,tr('Selección desde Dolphin'),
                    f"Dolphin: {count_text(len(request.paths))}.\n\n"+tr(BETA_WARNING),YES|NO,NO)!=YES:
                self.status.setText(tr('Selección de Dolphin cancelada. Ningún destino añadido.'))
                return False
            entries=self.studio.prepare_dolphin(arguments,confirmed=request.scope=="beta")
            self.update_scope_ui()
            for entry in entries:
                self._append_entry(entry["relative"],entry["revision"])
            self.update_actions()
            self.status.setText(tr('Dolphin · {0} carpeta(s) preparadas. Elige un diseño y confirma los cambios.', len(entries)))
            return True
        except (ValueError,*ERRORS) as exc:
            self.targets.clear()
            self.update_actions()
            self.status.setText(tr('Selección de Dolphin rechazada. Ningún destino añadido.'))
            self.alert(tr('Selección de Dolphin rechazada'),str(exc))
            return False

    def save_current(self):
        try:
            name,ok=W.QInputDialog.getText(self,tr('Guardar recurso'),tr('Nombre del diseño o icono (1–80 caracteres):'),
                    text=self.studio.saved_name or self.studio.source or "")
            if not ok:
                return
            self.studio.save_named_current(name)
            self.status.setText(tr('Recurso con nombre guardado en la biblioteca local. No aplicado.'))
        except (ValueError, *ERRORS) as exc:
            self.alert(tr('No se pudo guardar el recurso'), str(exc))

    def open_library(self):
        try:
            dlg=LibraryDialog(self.studio.profile,self)
            if run_dialog(dlg)==ACCEPTED and dlg.chosen_key:
                old=(self.studio.asset,self.studio.source,self.studio.design,self.studio.saved_name)
                try:
                    self.studio.choose_saved(dlg.chosen_key)
                    pixmap(self.studio.asset,170)
                    self.refresh_design()
                    self.status.setText(tr('Recurso de biblioteca preparado. No aplicado.'))
                except (ValueError, *ERRORS):
                    self.studio.asset,self.studio.source,self.studio.design,self.studio.saved_name=old
                    self.refresh_design()
                    raise
        except (ValueError, *ERRORS) as exc:
            self.alert(tr('No se pudo abrir la biblioteca'), str(exc))

    def alert(self,title,message):
        # No interpretar nombres de archivo, rutas o errores como HTML.
        box=W.QMessageBox(self)
        box.setIcon(enum(W.QMessageBox,"Icon","Warning"))
        box.setWindowTitle(title)
        tip,raw=friendly_error(message); raw=detail(raw)
        box.setTextFormat(PLAIN); box.setText(tip); box.setDetailedText(raw)
        box.setStandardButtons(OK)
        run_dialog(box)

    def closeEvent(self,event):
        try:
            self.studio.save_preferences()
        except (ValueError, *ERRORS) as exc:
            self.alert(tr('Configuración no guardada'),str(exc))
        super().closeEvent(event)

    def append_targets(self, relatives):
        existing = {self.targets.item(i).data(USER) for i in range(self.targets.count())}
        for rel in relatives:
            if rel in existing:
                continue
            try:
                # Verificación de destino por descriptor, nunca por resolver symlinks.
                if self.contextual:
                    entry=self.studio.inspect_context(self.studio.engine,rel)
                    rel=entry["relative"]
                elif self.studio.scope=="beta":
                    entry=self.studio.engine.inspect(rel)
                    rel=entry["relative"]
                else:
                    with self.studio.engine._root(writable=False) as root_fd, self.studio.engine._target(root_fd, rel, writable=False):
                        pass
            except ERRORS as exc:
                tip,raw=friendly_error(exc); raw=detail(raw)
                self.status.setText(tr('No se pudo añadir {0}. {1}', rel, tip))
                self.status.setToolTip(raw)
                continue
            self._append_entry(rel,entry["revision"] if self.studio.scope=="beta" or self.contextual else None)
            existing.add(rel)
        self.update_actions()

    def _append_entry(self,rel,revision=None):
        item=W.QListWidgetItem(self.studio.root.name if rel=="." else rel)
        item.setData(USER,rel)
        if revision is not None:
            item.setData(USER+1,revision)
        item.setToolTip(str(self.studio.root/rel))
        item.setCheckState(CHECKED)
        self.targets.addItem(item)

    def add_folders(self):
        dlg = FolderDialog(self.studio,self)
        if run_dialog(dlg) == ACCEPTED:
            self.append_targets(dlg.selected())

    def remove_folders(self):
        for item in self.targets.selectedItems():
            self.targets.takeItem(self.targets.row(item))
        self.update_actions()

    def active_targets(self):
        return [self.targets.item(i).data(USER) for i in range(self.targets.count()) if self.targets.item(i).checkState()==CHECKED]

    def update_actions(self, *_):
        if hasattr(self,"count"):
            n = len(self.active_targets())
            self.count.setText(count_text(n))
            self.empty_hint.setVisible(self.targets.count()==0)
            self.all_button.setEnabled(self.targets.count()>0 and n<self.targets.count())
            self.clear_button.setEnabled(self.targets.count()>0)
            self.apply_button.setEnabled(n > 0)
            self.restore_button.setEnabled(n > 0)

    def edit_design(self, **changes):
        try:
            self.studio.change_design(replace(self.studio.design, **changes))
            self.refresh_design()
            self.status.setText(tr('Diseño actualizado. Aún no se ha aplicado.'))
        except (ValueError, *ERRORS) as exc:
            self.status.setText(friendly_error(exc)[0])

    def custom_hex(self):
        try:
            col = color_value(self.hex.text().strip())
        except ValueError as exc:
            self.status.setText(tr('Escribe un color como #E7AD50 o usa Otro color…'))
            self.hex.setText(color_value(self.studio.design.color))
            return
        if col != color_value(self.studio.design.color):
            self.edit_design(color=col)

    def color_dialog(self):
        color = W.QColorDialog.getColor(G.QColor(color_value(self.studio.design.color)), self, tr('Color de carpeta'), enum(W.QColorDialog,'ColorDialogOption','DontUseNativeDialog'))
        if color.isValid():
            self.edit_design(color=color.name())

    def change_ink(self, *_):
        value = self.ink.currentData()
        if value == "custom":
            previous = self.studio.design.symbol_color
            chosen = W.QColorDialog.getColor(G.QColor("#FFFFFF" if previous=="auto" else previous), self, tr('Color del símbolo'), enum(W.QColorDialog,'ColorDialogOption','DontUseNativeDialog'))
            if not chosen.isValid():
                self.refresh_design()
                return
            value = chosen.name()
        self.edit_design(symbol_color=value)

    def refresh_design(self):
        design = self.studio.design
        for key, b in self.shape_buttons.items():
            b.setIcon(G.QIcon(pixmap(design_asset(Design(key,design.color)),47)))
            b.setChecked(key==design.shape)
        for key,b in self.symbol_buttons.items():
            b.setIcon(G.QIcon(pixmap(design_asset(Design("clasica",design.color,key,design.symbol_color)),29)))
            b.setChecked(key==design.symbol)
        # Para un color personalizado, desmarcar todos los preajustes.
        self.swatch_group.setExclusive(False)
        col = color_value(design.color)
        for name,b in self.swatch_buttons.items():
            b.setChecked(PALETTE[name].upper()==col)
        self.swatch_group.setExclusive(True)
        self.hex.setText(col)
        idx = self.ink.findData(design.symbol_color.upper() if design.symbol_color != "auto" else "auto")
        self.ink.setCurrentIndex(idx if idx>=0 else self.ink.findData("custom"))
        self.refresh_preview()

    def refresh_preview(self):
        asset = self.studio.asset
        self.preview.setPixmap(pixmap(asset,156))
        for size,p in self.previews.items():
            p.setPixmap(pixmap(asset,size))
        source = self.studio.source
        self.design_button.setEnabled(source is not None)
        self.mode.setText((tr('Importado · {0} (editar vuelve al diseño)', source) if source is not None else tr('Diseño · {0}', self.studio.saved_name or tr(SHAPES[self.studio.design.shape][0])))+"\n"+f"{asset.extension.upper()} · {asset.width} × {asset.height} px")

    def choose_icon(self):
        path,_ = W.QFileDialog.getOpenFileName(self,tr('Importar icono'),str(Path.home()),tr('Iconos (*.svg *.png *.ico *.SVG *.PNG *.ICO)'), options=enum(W.QFileDialog,'Option','DontUseNativeDialog'))
        if path:
            self.load_icon(path)

    def load_icon(self,path):
        old = self.studio.asset, self.studio.source, self.studio.saved_name
        try:
            self.studio.load_icon(path)
            self.refresh_preview()
            self.status.setText(tr('Icono importado y validado. No aplicado.'))
            if self.studio.profile is not None:
                try:
                    self.studio.remember_current()
                    self.status.setText(tr('Icono guardado en biblioteca local. No aplicado.'))
                except (ValueError, *ERRORS) as exc:
                    self.status.setText(tr('Icono válido en memoria, pero no se pudo guardar la copia XDG: {0}', detail(exc)))
        except (ValueError, *ERRORS) as exc:
            self.studio.asset,self.studio.source,self.studio.saved_name = old
            self.refresh_preview()
            if self.studio.profile is not None:
                self.alert(tr('Icono rechazado'),str(exc))
            else:
                W.QMessageBox.warning(self,tr('Icono rechazado'), detail(exc))
            self.status.setText(tr('Importación rechazada. Se conserva la vista previa anterior.'))

    def confirm(self,plan):
        verb=tr('Aplicar icono') if plan.action=="apply" else tr('Restaurar originales')
        lines=[tr('Modo normal') if plan.scope=="beta" else tr('Modo de prueba'),""]
        technical=[]
        if plan.asset:
            technical.append(tr('Icono validado: {0} · {1} × {2} px\nSHA-256: {3}', plan.asset.extension.upper(), plan.asset.width, plan.asset.height, plan.asset.digest))
        def icon_label(value):
            if value is None:
                return tr("predeterminado")
            if str(value).startswith("/"):
                return tr('icono personalizado (')+Path(value).name[:80]+")"
            return str(value)
        for entry in plan.entries:
            path=str(self.studio.root/entry["relative"])
            lines.append(path)
            if "error" in entry:
                lines.append(tr('  OMITIDA: ')+friendly_error(entry["error"])[0])
                technical.append(path+": "+detail(entry["error"]))
                continue
            lines.append(tr('  Icono actual: ')+icon_label(entry["icon"]))
            technical.append(path+tr('\n  Actual: ')+str(entry["icon"]))
            if plan.action=="apply":
                lines.append(tr('  Nuevo: diseño de la vista previa') if entry["would_change"] else tr('  Sin cambio visible previsto'))
                technical.append(tr('  Nuevo: ')+str(entry["proposed"]))
            elif plan.scope=="beta":
                lines.append(tr('  Recuperar: ')+(icon_label(entry["original_icon"]) if entry["has_history"] else tr('sin historial, no cambiará')))
                technical.append(tr('  Original: ')+str(entry["original_icon"]))
        if plan.scope=="beta" or plan.strict_batch:
            lines.append(tr('\nSi aparece una incidencia durante la operación, se detendrá el lote. Se conservan los respaldos de cambios anteriores.'))
        else:
            lines.append(tr('\nLas carpetas se procesan por separado; comprueba el resultado de cada una.'))
        summary=tr('El icono original queda respaldado. No se toca el contenido de las carpetas.') if plan.action=="apply" else tr('Se recupera el estado previo a GEOFRONT, si existe. Los cambios externos se bloquean.')
        dlg=DetailDialog(verb,f"{verb} · {count_text(len(plan.entries))}", "\n".join(lines),self,confirm=True,
                         asset=plan.asset, summary=summary, technical="\n".join(technical))
        return run_dialog(dlg)==ACCEPTED

    def show_results(self,results):
        lines = [f"{tr(r['status'])} · {r['folder']}"+("\n  "+friendly_error(r["error"])[0] if "error" in r else "") for r in results]
        technical="\n".join(f"{r['folder']}: {detail(r['error'])}" for r in results if "error" in r)
        ok = sum(r["status"] in ("Aplicado","Restaurado") for r in results)
        errors = sum("error" in r for r in results)
        notice=detail(refresh(self.studio.engine,results,enabled=self.studio.auto_refresh))
        warnings=self.studio.take_warnings()
        self.status.setText(tr('{0} cambio(s) confirmado(s) · {1} incidencia(s). ', ok, errors)+notice+(tr(' Avisos de persistencia: ver resultado.') if warnings else ""))
        lines.extend([notice]+list(map(detail,warnings)))
        run_dialog(DetailDialog(tr('Resultado'), tr('{0} icono(s) cambiado(s) · {1} incidencia(s)', ok, errors), "\n\n".join(lines),self,technical=technical))

    def perform(self,action):
        try:
            revisions=None
            if self.studio.scope=="beta" or self.contextual:
                revisions={self.targets.item(i).data(USER):self.targets.item(i).data(USER+1) for i in range(self.targets.count())}
            plan = self.studio.plan(action,self.active_targets(),selected_revisions=revisions)
            if (plan.scope=="beta" or plan.strict_batch) and any("error" in e for e in plan.entries):
                self.show_results([{"folder":str(self.studio.root/e["relative"]),"status":"Omitido",
                                    "error":e.get("error","Lote no confirmado por otra carpeta no verificable.")} for e in plan.entries])
                return
            if not self.confirm(plan):
                self.status.setText(tr('Operación cancelada. No se han aplicado cambios.'))
                return
            self.show_results(self.studio.execute(plan,confirmed=True))
            if plan.scope=="beta" or self.contextual:
                self.targets.clear()
                self.update_actions()
                self.status.setText(self.status.text()+tr(' Vuelve a seleccionar las carpetas para otra operación.'))
        except ERRORS as exc:
            self.alert(tr('Operación rechazada'),str(exc))
            self.status.setText(friendly_error(exc)[0])

    def open_history(self):
        run_dialog(HistoryDialog(self.studio,self))


def main(argv=None):
    initialize()
    parser = argparse.ArgumentParser(description=tr('GEOFRONT Folder Studio · modos de prueba y normal'))
    parser.add_argument("--lab-root",type=Path,default=Path.home()/"GFS-PRUEBA")
    parser.add_argument("--version",action="version",version=__version__)
    parser.add_argument("--dolphin",nargs=argparse.REMAINDER,metavar=tr('CARPETA'),help=tr('Preparar selección contextual local de Dolphin, sin aplicar'))
    args = parser.parse_args(argv)
    app = W.QApplication([sys.argv[0]])
    configure_qt_language(app)
    app.setApplicationName("geofront-folder-studio")
    app.setApplicationDisplayName("GEOFRONT Folder Studio")
    app.setWindowIcon(G.QIcon(str(APP_ICON)))
    if hasattr(app,"setDesktopFileName"):
        app.setDesktopFileName("io.geofront.FolderStudio.v04")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    try:
        try:
            profile=Profile()
        except ERRORS as exc:
            profile=None
            profile_error=str(exc)
        studio = Studio(args.lab_root,profile)
        if profile is None:
            studio.warnings.append("Perfil XDG no disponible: "+profile_error)
    except ERRORS as exc:
        box=W.QMessageBox()
        box.setWindowTitle(tr('Carpeta de pruebas no disponible'))
        box.setIcon(enum(W.QMessageBox,"Icon","Critical"))
        box.setTextFormat(PLAIN)
        box.setText(tr('No se pudo abrir la carpeta de pruebas GFS-PRUEBA. Si es tu primera instalación, abre instalar.sh desde el paquete extraído. Si ya tenías historial, conserva la carpeta original y revisa la información técnica.'))
        box.setDetailedText(detail(exc));box.setStandardButtons(OK)
        run_dialog(box)
        return 1
    window = MainWindow(studio,contextual=args.dolphin is not None)
    window.show()
    if args.dolphin is not None:
        window.load_dolphin(args.dolphin)
    return run_app(app)
