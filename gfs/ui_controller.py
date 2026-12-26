"""Orquestación de la GUI: ningún editor alternativo de .directory."""
from __future__ import annotations

import os
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import backend as b
from .backend import LabBackend, GFSError, Conflict, Pending, MAX_OPERATIONS
from .desktop_entry import FormatError
from .icons import IconAsset, design_asset, import_file
from .raster import IconError
from .designs import Design
from .beta import BetaBackend,BATCH_MAX
from .context_menu import selection as dolphin_selection, verify_local

ERRORS = (GFSError, OSError, FormatError, IconError)


@dataclass(frozen=True)
class Plan:
    action: str
    asset: IconAsset | None
    entries: tuple[dict, ...]
    scope: str = "lab"
    strict_batch: bool = False


class Studio:
    def __init__(self, root: Path, profile=None):
        self.lab_engine = LabBackend(root)
        self.engine = self.lab_engine
        self.scope = "lab"
        # Comprobar la raíz sin crear ni escribir nada.
        with self.engine._root(writable=False):
            pass
        self.design = Design()
        self.asset = design_asset(self.design)
        self.source: str | None = None
        self.saved_name: str | None = None
        self.profile = profile
        self.auto_refresh = True
        self.warnings = []
        if profile is not None:
            try:
                design, self.auto_refresh = profile.settings()
                self.change_design(design)
            except (ValueError, *ERRORS) as exc:
                self.warnings.append(f"Configuración: {exc}")
            self.sync_profile()

    def sync_profile(self):
        if self.profile is not None:
            try:
                self.warnings.extend(self.profile.sync(self.lab_engine))
            except (ValueError, *ERRORS) as exc:
                self.warnings.append(f"No se pudo copiar el historial/biblioteca XDG: {exc}. El journal de laboratorio se conserva.")

    def take_warnings(self):
        result = self.warnings[:]
        self.warnings.clear()
        return result

    def remember_current(self):
        if self.profile is None:
            return False
        design = self.design if self.source is None else None
        name = f"{self.design.shape} · {self.design.color} · {self.design.symbol}" if design else self.source
        self.profile.remember(self.asset, name, design)
        return True

    def save_named_current(self,name):
        if self.profile is None:
            raise GFSError("Biblioteca XDG no disponible.")
        design=self.design if self.source is None else None
        return self.profile.save_named(self.asset,name,design)

    def choose_saved(self, key):
        asset, name, design = self.profile.load_library(key)
        if design is not None:
            self.change_design(design)
            self.saved_name=name
        else:
            self.asset, self.source, self.saved_name = asset, name, None

    def prepare_dolphin(self, arguments, *, confirmed=False):
        """Validar todo antes de publicar la selección; sin aplicar ni restaurar."""
        request=dolphin_selection(arguments,self.lab_engine.root)
        if request.scope=="beta":
            if not confirmed:
                raise GFSError("Activar Beta desde Dolphin requiere confirmación explícita.")
            if self.profile is None:
                raise GFSError("Beta requiere ubicaciones XDG persistentes disponibles.")
            engine=BetaBackend()
        else:
            engine=self.lab_engine
        entries=[]
        for path in request.paths:
            entries.append(self.inspect_context(engine,path))
        self.engine,self.scope=engine,request.scope
        return tuple(entries)

    def inspect_context(self,engine,target,asset=None):
        rel=engine.relative(target)
        path=engine.root/rel
        expected=verify_local(path)
        if engine is self.lab_engine:
            with engine._root() as root_fd, engine._target(root_fd,rel) as fd, engine._journal(root_fd,create=False) as journal:
                if journal is not None:
                    journal.guard(rel,b._stable(fd))
                    active=journal.active(rel)
                    if active and not b._persistent_matches(b._snapshot(fd),journal.bound_snapshot(active,"after"),strict=True):
                        raise Conflict("La carpeta o su .directory cambió desde GEOFRONT.")
        entry=engine.inspect(rel,asset)
        if entry["identity"]!=expected or verify_local(path)!=expected:
            raise Conflict("La carpeta cambió durante la preparación de Dolphin.")
        return entry

    def save_preferences(self):
        if self.profile is not None:
            self.profile.save_settings(self.design, self.auto_refresh)


    def switch_mode(self,scope,*,confirmed=False):
        if scope=="lab":
            self.engine,self.scope=self.lab_engine,"lab"
            return
        if scope!="beta" or not confirmed:
            raise GFSError("Activar Beta requiere confirmación explícita.")
        if self.profile is None:
            raise GFSError("Beta requiere ubicaciones XDG persistentes disponibles.")
        self.engine,self.scope=BetaBackend(),"beta"

    @property
    def root(self):
        return self.engine.root

    def change_design(self, design: Design):
        asset = design_asset(design)
        self.design, self.asset, self.source, self.saved_name = design, asset, None, None

    def load_icon(self, path: str):
        asset = import_file(path)
        self.asset, self.source, self.saved_name = asset, Path(path).name, None

    def children(self, relative: str):
        """Enumerar solo carpetas verificadas por los descriptores del motor."""
        if self.scope=="beta":
            return self.engine.children(relative)
        relative = self.engine.relative(relative)
        children = []
        with self.engine._root(writable=False) as root_fd:
            with self.engine._target(root_fd, relative, writable=False) as fd:
                with os.scandir(fd) as entries:
                    for entry in entries:
                        try:
                            if not entry.is_dir(follow_symlinks=False):
                                continue
                            rel = self.engine.relative(Path(relative) / entry.name)
                            with self.engine._target(root_fd, rel, writable=False):
                                children.append(rel)
                        except ERRORS:
                            continue
        return sorted(children, key=str.casefold)

    def plan(self, action: str, targets: list[str], *, selected_revisions=None) -> Plan:
        if action not in ("apply", "restore"):
            raise GFSError("Operación desconocida.")
        limit=BATCH_MAX if self.scope=="beta" or selected_revisions is not None else MAX_OPERATIONS
        if not targets or len(targets) > limit:
            raise GFSError(f"Selecciona entre 1 y {limit} carpetas.")
        asset = self.asset if action == "apply" else None
        entries = []
        seen = set()
        for target in targets:
            try:
                rel = self.engine.relative(target)
                if rel in seen:
                    continue
                seen.add(rel)
                entry=self.inspect_context(self.engine,rel,asset) if self.scope=="lab" and selected_revisions is not None else self.engine.inspect(rel, asset)
                if selected_revisions is not None and selected_revisions.get(rel)!=entry["revision"]:
                    raise Conflict("Identidad, permisos, atributos o .directory cambiaron desde su selección. Quita la fila y vuelve a elegirla.")
                entries.append(entry)
            except ERRORS as exc:
                entries.append({"relative": str(target), "error": str(exc)})
        return Plan(action, asset, tuple(entries), self.scope, selected_revisions is not None)

    def execute(self, plan: Plan, *, confirmed: bool = False):
        if not confirmed:
            return []
        if plan.scope!=self.scope:
            raise GFSError("El modo cambió. Vuelve a seleccionar y confirmar.")
        batch = uuid.uuid4().hex
        results = []
        if self.scope=="beta" or plan.strict_batch:
            # Revalidar todo el lote antes de modificar el primer destino.
            errors={}
            for entry in plan.entries:
                rel=entry["relative"]
                try:
                    if "error" in entry:
                        raise GFSError(entry["error"])
                    current=self.inspect_context(self.engine,rel,plan.asset) if self.scope=="lab" and plan.strict_batch else self.engine.inspect(rel,plan.asset)
                    if current["revision"]!=entry["revision"] or current["proposed"]!=entry["proposed"]:
                        raise Conflict("Cambió desde la confirmación.")
                except (ValueError,*ERRORS) as exc:
                    errors[rel]=str(exc)
            if errors:
                return [{"folder":str(self.root/e["relative"]),"status":"Omitido",
                         "error":errors.get(e["relative"],"Lote detenido por otra carpeta no verificable.")}
                         for e in plan.entries]
        stopped=False
        for entry in plan.entries:
            rel = entry["relative"]
            if stopped:
                results.append({"folder":str(self.root/rel),"status":"Omitido","error":"Lote detenido tras una incidencia."})
                continue
            if "error" in entry:
                results.append({"folder": rel, "status": "Omitido", "error": entry["error"]})
                continue
            try:
                if plan.action == "apply":
                    result = self.engine.apply(rel, plan.asset,
                        expected_revision=entry["revision"], expected_icon=entry["proposed"], batch=batch)
                else:
                    # El motor conserva su propia comprobación de conflicto al restaurar.
                    if self.engine.inspect(rel)["revision"] != entry["revision"]:
                        raise Conflict("El destino cambió desde la confirmación.")
                    if self.scope=="beta":
                        result = self.engine.restore(rel,expected_revision=entry["revision"],batch=batch)
                    else:
                        result = self.engine.restore(rel, batch=batch, expected_revision=entry["revision"])
                results.append(result)
            except ERRORS as exc:
                status = "Pendiente" if isinstance(exc, Pending) else "Conflicto" if isinstance(exc, Conflict) else "Error"
                results.append({"folder": str(self.root/rel), "status": status, "error": str(exc)})
                if self.scope=="beta" or plan.strict_batch:
                    stopped=True
        # Las incidencias de la copia XDG no revierten ni falsean
        # el resultado de una transacción confirmada en el laboratorio.
        if self.profile is not None:
            if plan.action == "apply" and any(r.get("status") in ("Aplicado","Sin cambios") for r in results):
                try:
                    design = self.design if self.source is None and self.asset == plan.asset else None
                    self.profile.remember(plan.asset, self.source or "Diseño aplicado", design)
                except (ValueError, *ERRORS) as exc:
                    self.warnings.append(f"No se pudo guardar en biblioteca XDG: {exc}")
            if self.scope=="lab":
                self.sync_profile()
        return results

    def history(self):
        return self.engine.history()

    def all_history(self):
        rows=[]; warnings=[]
        try:
            for op in self.lab_engine.history():
                rows.append({**op,"scope":"Laboratorio","folder":str(self.lab_engine.root/op["relative"]),"location":"Historial anterior"})
        except ERRORS as exc:
            warnings.append(f"Laboratorio: {exc}")
        if self.profile is not None:
            try:
                beta=self.engine if self.scope=="beta" else BetaBackend()
                rows.extend(beta.history())
            except ERRORS as exc:
                warnings.append(f"Beta: {exc}")
        return sorted(rows,key=lambda x:x["time"]),warnings

    def recover(self, *, confirmed=False):
        if not confirmed:
            return []
        rows = self.engine.recover()
        if self.scope=="lab":
            self.sync_profile()
        return rows
