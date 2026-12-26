# Validación 1.0.0 (CachyOS y Kubuntu)

Realiza estas pruebas antes de la primera publicación. Mantén 0.5.2 como
punto de retorno. No muevas ni copies entre equipos los journals existentes.

1. En CachyOS, cierra las versiones anteriores y anota el historial actual
   de forma local; comprueba que no hay pendientes. Verifica el SHA-256
   externo y el manifiesto. Extrae 1.0.0 en HOME, instala desde Dolphin y
   abre el acceso versionado. Comprueba historial y favorito anteriores.
2. En Kubuntu 26.04.1 LTS mínimo, empieza desde una instantánea limpia
   si quieres repetir la instalación; conserva la VM validada para
   comprobar actualización. Con HOME 750, XDG 775, paquete 775,
   umask 002 y grupo realmente privado, no cambies permisos. Ejecuta
   los diagnósticos `--xdg` y `--paquete`. Instala desde el gestor,
   aceptando únicamente la preparación oficial de dependencias si falta.
3. En ambos, crea carpetas ficticias en modo de prueba y en HOME, con archivos
   y subcarpetas. Selección individual y múltiple desde Dolphin; cancela
   una confirmación y comprueba que no cambia nada. Guarda un diseño propio
   como favorito. Aplica, restaura y verifica permisos y contenidos.
4. Genera el banco de 15 archivos usando
   `python3 -B validar_contenido.py crear`. Guarda la ruta devuelta
   localmente. Aplica a las tres carpetas del banco y comprueba
   `python3 -B validar_contenido.py verificar --fase aplicado "RUTA_DEL_BANCO"`.
5. Reinicia el sistema tras verificar que no hay pendientes. Abre 1.0.0,
   activa el modo normal explícitamente y restaura las tres. Comprueba
   `python3 -B validar_contenido.py verificar --fase restaurado "RUTA_DEL_BANCO"`.
   Las tres restauraciones deben preservar metadatos y SHA-256. No cambies
   ninguna ruta del historial a mano.
6. Retira y reinstala el menú contextual desde el gestor. Desinstala 1.0.0
   y comprueba que no elimina la versión anterior ni los diseños/datos.
   Reinstala y verifica historial, favorito y el banco de nuevo.
7. Ejecuta las pruebas desde el paquete extraído, con Qt Widgets / QtSvg:
   `QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests -v`.
   Las pruebas de cuenta/grupo simulan registros locales; los permisos/ACL
   del hogar temporal son reales. No se modifican las cuentas del sistema.
8. Si cualquier prueba falla, conserva el paquete anterior y los datos;
   no publiques la nueva versión. Comparte únicamente la información
   técnica redactada y un ejemplo ficticio.

La base 0.5.2 superó el recorrido real en ambas máquinas. Estas pruebas
permiten verificar específicamente 1.0.0 antes de autorizar su publicación.


## Validación adicional ES/EN / Additional ES/EN validation

Realiza estos pasos tanto en CachyOS como en Kubuntu. No hace falta cambiar
el idioma de todo el sistema para las comprobaciones manuales.

1. Abre Ajustes → Idioma. Escoge Automático y comprueba el idioma del sistema.
2. Cambia a English. Comprueba Settings, Test mode, Enable normal mode,
   History, Library and favorites, Import icon, Apply icon y Restore original.
   Inspecciona también el selector de carpetas, el aviso de modo normal y
   las confirmaciones. Cancela una operación: nada debe cambiar.
3. Con las carpetas ficticias seleccionadas y un favorito visible, cambia a
   Español. Deben conservarse la selección, su revisión y la vista previa.
4. Escoge English, cierra y vuelve a abrir desde KDE y desde Dolphin. El
   editor conserva la preferencia. El menú contextual sigue el idioma de KDE;
   para verificar su variante inglesa, utiliza una sesión KDE en inglés.
5. Abre Ayuda/Help → Gestionar instalación/Manage installation. Verifica
   los textos del gestor y cancela un diálogo. Desinstala y reinstala desde
   el ZIP; el idioma, historial, favoritos y respaldos permanecen.
6. Repite aplicación, reinicio, restauración y verificación SHA-256 con los
   tres destinos ficticios. No uses carpetas reales hasta validar ambas máquinas.

Repeat in both target systems: Automatic selection should follow the system
message locale; choose English and Español manually, check all dialogs,
cancel an operation, switch without losing selection or preview, reopen via
Dolphin, and uninstall/reinstall without losing the language preference or
other data. Run the existing fictional-bank integrity steps above before and
after a reboot. KDE menus follow KDE's locale, not the editor override.
