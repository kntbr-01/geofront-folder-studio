# Restauración / Restoration

## Español

1. Trabaja primero en GFS-PRUEBA con archivos ficticios. Guarda un respaldo
   independiente de los datos valiosos antes de experimentar.
2. Cierra otras versiones de GEOFRONT. Abre **Historial**, comprueba que no
   hay pendientes, y selecciona exactamente la misma carpeta en el modo
   que se utilizó al aplicar. Beta exige una nueva aprobación al reiniciar.
3. Pulsa **Restaurar original…** y confirma. Si había un .directory
   original, se recuperan sus bytes y metadatos respaldados (incluido un
   icono original personalizado); si no existía, solo se retira el archivo
   gestionado. F5 si Dolphin no refresca.
4. Si se detecta edición externa de .directory, carpeta sustituida, movida,
   renombrada, ACL insegura, identidad ambigua u operación interrumpida,
   detente. Conserva el journal y los respaldos. Usa **Historial →
   Revisar pendientes** en el ámbito correspondiente si está habilitado.
   No cambies rutas, permisos ni archivos para forzar una restauración.
5. La herramienta `python3 -B recuperar_identidad.py --modo laboratorio`
   o `--modo beta` es únicamente para revisar diarios v1 antiguos.
   No se requiere para un journal schema 2 normal. No confirma nada sin
   la huella exacta y una revisión explícita del mismo volumen/subvolumen
   y rutas. Si hay duda, no confirmes.

La desinstalación no restaura automáticamente ni elimina iconos. Si quieres
retirar GEOFRONT, restaura primero lo que necesites. Los datos de usuario
se conservan en XDG (habitualmente `~/.local/share/geofront-folder-studio`,
`~/.config/geofront-folder-studio`, `~/.local/state/geofront-folder-studio`)
y en el estado privado del laboratorio. No copies el journal a otro equipo:
contiene identidades persistentes de objetos y rutas locales.

Para probar integridad sin tocar datos reales:

    python3 -B validar_contenido.py crear

Copia la ruta ficticia que imprime, selecciona las tres carpetas del banco,
aplica un diseño, y ejecuta:

    python3 -B validar_contenido.py verificar --fase aplicado "RUTA_DEL_BANCO"

Reinicia solo cuando no haya operaciones pendientes. Vuelve a seleccionar
las tres carpetas y restaura:

    python3 -B validar_contenido.py verificar --fase restaurado "RUTA_DEL_BANCO"

Se verifican 15 archivos, identidad, permisos, metadatos, originales y
archivos ocultos. El banco se genera localmente; no se incluyen bancos
existentes ni sus manifiestos en la distribución.

## English

Use a fictional laboratory first, and independent backups for important
data. Select the same folder(s) in the original scope. Restricted Beta
requires explicit opt-in again after restart. Check History and click
**Restaurar original…**; confirm the paths. The original .directory bytes
and recorded metadata are recovered, or the managed file is removed if it
was originally absent. Press F5 in Dolphin if needed.

If a folder was moved/replaced, an external .directory edit is detected,
ACLs are uncertain or an operation is pending, stop. Keep the journal and
backups, review pending operations in the correct scope, and seek
assistance. Never edit security metadata to force a restore. Legacy v1
identity recovery is deliberately explicit and cannot prove an object's
historic origin retrospectively. See the Spanish steps above.

Uninstall removes the versioned program and accesses, not your data or
icons. The content integrity helper generates fictional data locally; it
does not scan a real user archive. No journal or prior test bank is shipped.
