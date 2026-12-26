# GEOFRONT Folder Studio

[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-FFDD00?style=for-the-badge&logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/kntbr01)

[English](README.md) · [Guía gráfica](GUIA_INSTALACION.html)

🎨 [Descarga 272 iconos de carpeta gratuitos](https://github.com/kntbr-01/geofront-folder-collections/releases/tag/v1.0.0)

**Versión 1.0.0 · Linux / KDE Plasma 6 / Dolphin**

Personaliza los iconos de tus carpetas desde una interfaz gráfica. Combina
ocho formas originales, colores y símbolos o importa SVG, PNG e ICO.
Previsualiza a varios tamaños y selecciona una o varias carpetas. GEOFRONT
guarda los metadatos originales para poder restaurarlos.

![Editor GEOFRONT en un laboratorio ficticio](docs/images/editor-es.png)

## Funciones

- Formas, colores de paleta o hexadecimales, símbolos y vista previa.
- Importación validada, almacén local persistente, biblioteca con nombres
  propios y favoritos.
- Selección individual o múltiple, confirmación y menú contextual de Dolphin.
- Instalador/desinstalador gráfico de usuario. Historial, respaldos, diseños e
  iconos conservados al reinstalar. Sin cambiar el tema global.
- Modo de prueba por defecto; modo normal restringido con consentimiento por sesión
  para destinos concretos dentro de HOME.

## Requisitos y sistemas comprobados

| Elemento | Requisito o estado |
| --- | --- |
| Escritorio | KDE Plasma 6 con Dolphin |
| Python | 3.10 o posterior, Qt Widgets y QtSvg |
| Binding recomendado | PySide6 (Qt 6) de la distribución |
| Alternativas existentes | PyQt6/PyQt5, con sus respectivas condiciones de licencia |
| Almacenamiento | FS local con ACL verificables, identidad persistente y operaciones Linux necesarias |
| CachyOS | 1.0.0 ES/EN validada en KDE real: actualización, persistencia del inglés tras reinicio, restauración y SHA-256 |
| Kubuntu 26.04.1 LTS mínimo | 1.0.0 ES/EN validada en VM limpia: instalación, ambos idiomas, reinicio, restauración y SHA-256 |

La 1.0.0 congela el motor de la 0.5.2. Consulta las pruebas de esta versión
en [TEST_RESULTS.md](docs/TEST_RESULTS.md). La validación de escritorio
real se repitió con la 1.0.0 bilingüe el 26 de diciembre de 2026; no supone
certificar todas las configuraciones. ext4 y Btrfs son los casos ensayados. No se admiten
otros escritorios, redes, unidades externas ni Windows/macOS.

## Instalación gráfica

1. Descarga el ZIP de una fuente de confianza y comprueba su SHA-256 externo.
2. Extrae en una carpeta normal de tu HOME, fuera de los almacenes internos
   de GEOFRONT. Abre **instalar.sh** en Dolphin (Ejecutar, no editar).
3. El gestor detecta Python y Qt. Si falta Qt en un Kubuntu compatible,
   puede ofrecer preparar dos paquetes oficiales mediante APT/polkit.
   Puedes cancelar. Solo esta preparación separada puede pedir permisos
   administrativos e Internet; GEOFRONT nunca se ejecuta con sudo/root.
4. Confirma la instalación. Abre **GEOFRONT Folder Studio · 1.0.0** desde
   KDE o clic derecho en Dolphin → **Personalizar con GEOFRONT · 1.0.0**.
   Reabre Dolphin si el menú tarda en aparecer.

En Kubuntu: `python3-pyside6.qtwidgets` y `python3-pyside6.qtsvg`. En
CachyOS actualizado: `pyside6` de los repositorios oficiales. No se usa
pip, no se añaden repositorios ni se automatiza pacman. Las bibliotecas
del sistema no se incluyen en el ZIP. El editor, gestor de instalación, avisos y diagnóstico están disponibles en español e inglés.

Comprobaciones técnicas opcionales desde la carpeta extraída:

```sh
sha256sum -c --quiet MANIFEST.sha256
sh diagnostico.sh --xdg
sh diagnostico.sh --paquete
sh diagnostico.sh --texto
```

El manifiesto comprueba integridad, no autenticidad. No ejecutes un paquete
de origen desconocido. El ZIP no está firmado criptográficamente.

## Idioma

La opción inicial es **Automático**: español si el idioma de mensajes del
sistema es español, inglés en los demás casos. En **Ajustes → Idioma** puedes
elegir Automático, Español o English. Guardar actualiza el editor al instante
sin aplicar iconos ni perder la selección. Se guarda en `language.json` en la
configuración XDG privada. El gestor usa esa preferencia al abrirlo de nuevo.
Los menús de KDE/Dolphin siguen el idioma de KDE; los diálogos de autorización
o instalación de paquetes externos y los detalles del SO pueden seguir su
propio idioma.

Los identificadores internos de ámbito, historial, favoritos, claves de diseño
y JSON no se traducen. Modo normal mantiene la confirmación por sesión y todas
las protecciones. Empieza con datos ficticios antes de personalizar carpetas importantes.

## Personaliza y restaura

1. Empieza con datos ficticios. El instalador prepara `~/GFS-PRUEBA` si
   no hay historial que exija conservar una raíz anterior.
2. Selecciona las carpetas, elige el diseño y comprueba la vista previa.
   Pulsa **Aplicar icono…** y confirma las rutas. Abrir desde Dolphin
   nunca aplica cambios por sí solo.
3. Vuelve a seleccionar los mismos destinos y pulsa **Restaurar original…**.
   Se recupera el estado original de .directory si hay respaldo; si antes
   no existía, se elimina únicamente el archivo gestionado. Si hay un
   conflicto, revisa **Historial** y no fuerces cambios.
4. Si Dolphin no redibuja el icono, pulsa F5.

El modo normal sigue siendo una función restringida para pruebas controladas. Solo se
modifica .directory y el temporal propio de las carpetas seleccionadas, no
su contenido ni subcarpetas. Haz copias independientes de datos valiosos.
Consulta [la guía de restauración](docs/RESTORATION.md) y
[la política de permisos](docs/PERMISSIONS.md).

## Actualización y desinstalación

Cierra todas las ventanas y resuelve las operaciones pendientes antes de
instalar 1.0.0. Si instalaste el borrador 1.0.0 anterior (solo en español), retíralo con su propio gestor antes de instalar este ZIP: ambos comparten ruta y versión; los datos se conservan. No sobrescribas una instalación a mano. Puede coexistir con anteriores; utiliza su acceso versionado,
sin ejecutar distintas versiones simultáneamente. No cambia el esquema
del journal ni la biblioteca. **Ayuda → Gestionar instalación…** o
**desinstalar.sh** retiran solo 1.0.0 y sus accesos. Restaurar los iconos
es una operación separada. No se borran historial, copias, favoritos,
iconos, configuración ni el laboratorio.

## Desarrollo y pruebas

El motor solo usa la biblioteca estándar de Python e interfaces Linux.
Para las pruebas gráficas debe haber Qt Widgets y QtSvg:

```sh
QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests -v
```

Ejecutar sin sudo, desde un FS local con ACL e identidad verificables. Los
tests crean hogares temporales ficticios. Documentación técnica:
[arquitectura](docs/ARCHITECTURE.md), [resultados](docs/TEST_RESULTS.md),
[registro de cambios](CHANGELOG.md) y [seguridad](SECURITY.md). Repite la
[validación local](docs/VALIDATION.md) antes de publicar futuras versiones.

## Autoría y licencias

Proyecto independiente inspirado en [Cromaleta](https://github.com/sleepyyhctrr/cromaleta).
No se identificó código, interfaz gráfica ni iconos de Cromaleta en el
material retenido; se conserva su reconocimiento y licencia de referencia.
Código y recursos propios preparados bajo [MIT](LICENSE); **titular: kntbr-01**. Las dependencias
externas mantienen sus condiciones: [THIRD_PARTY.md](THIRD_PARTY.md).
Desarrollo asistido por IA bajo la dirección de kntbr-01, quien definió los
requisitos, notificó los problemas y realizó personalmente las pruebas en
los escritorios. Proyecto independiente, sin afiliación con proyectos externos.
