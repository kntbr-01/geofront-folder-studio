# Third-party notices / Avisos de terceros

This source-only release package contains the project's own Python/shell
implementation, documentation and original graphics. It does not vendor
Python, Qt, KDE, system binaries, wheels or virtual environments.

## Inspiration / Inspiración

**[Cromaleta](https://github.com/sleepyyhctrr/cromaleta)** — Copyright (c)
2026 Cromaleta contributors. MIT. Inspiration for folder customisation
and restoration. The development record states that no Cromaleta source
code, artwork, layout assets or icons were integrated. The retained
Python/Linux implementation and graphics were reviewed against that
record; no incorporated upstream files or copyright notices were found.
This is not a forensic proof of independent creation. The upstream
[LICENSE](https://github.com/sleepyyhctrr/cromaleta/blob/main/LICENSE)
was checked and is reproduced in
[licenses/Cromaleta-MIT.txt](licenses/Cromaleta-MIT.txt) as a reference and
recognition, not as a claim that the project is a fork.

KDE/KIO: behaviour of .directory and the public KDirNotify D-Bus
interface are functional references. No KDE source or KDE/Breeze icon
art is included. [KIO project](https://github.com/KDE/kio).

## External runtime dependencies / Dependencias externas

| Dependency | Role | License/reference |
| --- | --- | --- |
| CPython 3.10+ | Standard library, interpreter | [Python Software Foundation licensing](https://docs.python.org/3/license.html) |
| Qt for Python / PySide6 (recommended) | Qt Widgets, QtSvg; bindings and Shiboken | [LGPLv3/GPLv3 or commercial, module-specific terms](https://doc.qt.io/qtforpython-6/licenses.html) |
| Qt | System GUI libraries | [Qt licensing](https://www.qt.io/licensing/) |
| PyQt6 / PyQt5 (compatibility) | Alternate Python binding | [GPLv3 or commercial, not LGPL](https://www.riverbankcomputing.com/software/pyqt/intro/) |
| KDE Plasma, Dolphin, KIO | Host desktop, .directory, contextual menu | [KDE licensing policy](https://community.kde.org/Policies/Licensing_Policy); component-specific terms |
| D-Bus (dbus-send) | Optional session notification to KIO | [D-Bus project](https://www.freedesktop.org/wiki/Software/dbus/) |
| KDialog / Zenity, polkit, APT | Optional dependency preparation/dialogs | System packages; respective notices shipped by the distribution |
| Linux kernel / libc | POSIX/Linux syscalls, statx, handles, Btrfs ioctls, ACL attributes | [Linux UAPI](https://github.com/torvalds/linux/blob/master/include/uapi/linux/btrfs.h), system-component licenses |

The source, documentation and original graphics of GEOFRONT are released
under MIT. The MIT notice does not relicense these external dependencies.
The package does not distribute a combined binary or dependency runtime.
When redistributing an application together with Qt/PySide/PyQt, review
the applicable terms, provide required notices and fulfil the applicable
source/relinking obligations; in particular PyQt is GPLv3 or commercial
and is not LGPL. Source MIT compatibility with GPL does not exempt a
combined distribution from GPL requirements. Prefer the system PySide6
path for the intended source release; no PyQt wheels are bundled.

Package references: [Ubuntu Qt Widgets](https://packages.ubuntu.com/resolute/python3-pyside6.qtwidgets),
[Ubuntu QtSvg](https://packages.ubuntu.com/resolute/python3-pyside6.qtsvg),
[Arch PySide6](https://archlinux.org/packages/extra/x86_64/pyside6/).
Exact system package versions vary with the installed distribution;
the user supplies them. The 1.0.0 automated test environment is recorded
in [TEST_RESULTS.md](docs/TEST_RESULTS.md). Pillow/ffmpeg/librsvg were
used in earlier independent validation, not required or distributed.

## Asset provenance / Procedencia de recursos

- assets/geofront-app.svg: original graphite/amber application mark.
- assets/geofront-lab.svg: original laboratory illustration.
- assets/geofront-muestra.png and .ico: original sample folder (ICO embeds
  the same PNG). No photographs, third-party logos, fonts or audio.
- assets/catalogo-formas.png: raster preview of the eight original
  programmatically generated shapes.
- gfs/designs.py: original geometric shapes and glyphs; no icon font.
- docs/images/*.png: freshly captured fictional test interface; no host
  desktop, personal history or imported assets. System GUI/font rendered
  by Qt; no font files or KDE theme artwork included.

The public package does not distribute anyone's personal imported icon
library. An inert old colour-key mapping exists only to keep old local
preferences valid; the public palette uses a generic colour name.
No trademark clearance search or affiliation is asserted for any name.

Optional, manual GitHub Actions regression workflow uses [actions/checkout v4.2.2](https://github.com/actions/checkout/releases/tag/v4.2.2) (external CI action; MIT, not vendored). It does not publish releases or upload artifacts.
