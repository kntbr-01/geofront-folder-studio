# GEOFRONT Folder Studio

[![Buy Me a Coffee](https://img.shields.io/badge/Buy%20Me%20a%20Coffee-FFDD00?style=for-the-badge&logo=buymeacoffee&logoColor=black)](https://buymeacoffee.com/kntbr01)

[Español](README.es.md) · [Visual installation guide](INSTALLATION_GUIDE.html)

🎨 [Download 272 free folder icons](https://github.com/kntbr-01/geofront-folder-collections/releases/tag/v1.0.0)

**Version 1.0.0 · Linux / KDE Plasma 6 / Dolphin**

Personalise folder icons locally with a graphical editor. Choose original
folder shapes, colours and symbols, or import your own SVG, PNG or ICO.
Preview the result, select one or several folders, then explicitly confirm
the change. GEOFRONT keeps the original .directory metadata and a local
history so that you can restore the original icon.

![GEOFRONT editor in a fictional laboratory](docs/images/editor-en.png)

## Features

- Eight original folder shapes, colour palette and custom hex colours, symbols,
  multiple-size previews and safe SVG/PNG/ICO import.
- Reusable named designs, favourites and content-addressed icon storage.
- Individual or multiple selection and explicit confirmation; KDE Dolphin
  context-menu integration.
- Per-user graphical installation and removal. Local backups, favourites and
  history survive removal and reinstall. No global icon-theme modification.
- Test mode is the default. Normal mode requires separate
  consent each session for eligible local directories inside HOME.

## Requirements and verified environments

| Item | Requirement/status |
| --- | --- |
| Desktop | KDE Plasma 6 with Dolphin |
| Python | Python 3.10+ and working Qt Widgets / QtSvg |
| Recommended binding | PySide6 (Qt 6) from the distribution |
| Other supported bindings | PyQt6/PyQt5 are existing compatibility paths, subject to their own licensing terms |
| Filesystem | Local filesystem with readable ACLs, stable object identity and required Linux operations; ext4 and Btrfs are the exercised cases |
| CachyOS | 1.0.0 ES/EN verified on a real KDE system: update, English-language persistence after reboot, restoration and SHA-256 integrity |
| Kubuntu 26.04.1 LTS minimal | 1.0.0 ES/EN verified on a clean KDE VM: installation, both languages, restart, restoration and SHA-256 integrity |

1.0.0 freezes the tested engine from 0.5.2. The version-specific automated
results are in [TEST_RESULTS.md](docs/TEST_RESULTS.md). The actual desktop
validation above was repeated on the bilingual 1.0.0 on 26 December 2026;
it does not certify every distribution or filesystem. No other desktop, network filesystem,
external drive or Windows/macOS support is promised.

## Install

1. Download the trusted release ZIP and verify its external SHA-256 checksum.
2. Extract into a normal directory within your HOME (outside GEOFRONT's
   internal XDG stores). Open the folder in Dolphin and run **instalar.sh**.
3. If Qt is ready, confirm installation in the graphical manager. If the
   supported Kubuntu environment lacks Qt, the separate dependency preparation
   can offer to install the two official packages via APT/polkit. Only that
   dependency preparation may request system administrator authorisation or
   Internet access; you can decline. GEOFRONT itself never runs as root.
4. Open **GEOFRONT Folder Studio · 1.0.0** from the KDE application menu.
   Select folders in Dolphin and use **Customize with GEOFRONT · 1.0.0**.
   Reopen Dolphin if its context menu is cached.

Kubuntu: `python3-pyside6.qtwidgets` and `python3-pyside6.qtsvg`.
CachyOS: `pyside6` from the official repositories on a fully updated system.
No pip installation, bundled Qt, new repositories or automatic Arch package
installation. If graphical execution is unavailable, see the local visual
guide. The editor, setup manager, warnings and diagnostics are available in English and Spanish.

Optional terminal diagnostics from the extracted directory:

```sh
sha256sum -c --quiet MANIFEST.sha256
sh diagnostico.sh --xdg
sh diagnostico.sh --paquete
sh diagnostico.sh --texto
```

The internal manifest verifies file content, not authorship; only run trusted
packages. The ZIP is not cryptographically signed.

## Language

The initial choice is **Automatic**: Spanish for a Spanish system message
locale and English otherwise. In **Settings → Language**, select Automatic,
Español or English; saving updates the editor immediately without modifying
folder icons or losing the selection. The choice is saved privately in
`language.json` in the existing XDG configuration directory. The installer
reads it next time it starts. KDE/Dolphin shortcuts follow KDE's locale,
independently of the app preference; external authorization/package manager
dialogs and raw OS diagnostics may follow the system locale.

The internal scope identifiers, journal, favorite names, design keys and JSON
protocol are unchanged. Normal mode remains restricted and explicitly enabled
per session. Start with fictional test data before applying changes to important folders.

## Use and restore

1. Work with fictional test folders first. The installer prepares
   `~/GFS-PRUEBA` if no history requires an existing laboratory.
2. Choose folder(s) and a design. Nothing changes until **Apply icon…**
   is confirmed. Context-menu entry only prepares a selection.
3. To restore, select the same folders in the same scope and click
   **Restore original…**. GEOFRONT restores the original metadata/icon
   from its record or removes the originally absent .directory; it does not
   simply remove every Icon key. If a folder moved, was replaced, or metadata
   changed externally, stop and inspect **History**. Do not edit the journal.
4. If Dolphin is slow to refresh, press F5.

In normal mode select only local, specifically authorised folders
for testing. Existing contents are not traversed or changed, and there is no
recursive icon application. Protect valuable data with independent backups.
See [Restoration and safety](docs/RESTORATION.md).

## Update or uninstall

Close all GEOFRONT windows and ensure there are no unresolved operations.
Install 1.0.0 alongside older versions. If you installed the earlier **Spanish-only 1.0.0 review package**, uninstall that exact build using its own manager first (same version and install path); data and backups are preserved. Never overwrite an installed build manually. The existing per-user XDG data and
journal schema are unchanged. Use the versioned menu entry. Do not run
multiple versions simultaneously. To uninstall, use **Help → Manage installation…** or **desinstalar.sh**. Only 1.0.0's program and owned accesses
are removed. Restoring icons is a separate action; uninstall does not
restore icons or delete the history, backups, icon store or favourites.
Prior versions and the laboratory remain.

## Develop and test

The engine uses the Python standard library and Linux interfaces; the GUI
uses the system Qt binding. With Qt Widgets and QtSvg available, run from
a local ext4/Btrfs directory as an ordinary user:

```sh
QT_QPA_PLATFORM=offscreen python3 -B -m unittest discover -s tests -v
```

Tests create controlled temporary homes. They must not be run with sudo.
See [architecture](docs/ARCHITECTURE.md), [permissions](docs/PERMISSIONS.md)
and [regressions](docs/TEST_RESULTS.md). For future changes, repeat the [local validation](docs/VALIDATION.md).

## Credits and licensing

Independent project inspired by [Cromaleta](https://github.com/sleepyyhctrr/cromaleta).
No Cromaleta code, UI artwork or icon assets were identified in the retained
implementation; its copyright and MIT reference are retained. The project's
own source and original resources are prepared under [MIT](LICENSE); the
copyright holder is **kntbr-01**.
Third-party dependencies have separate terms: [THIRD_PARTY.md](THIRD_PARTY.md).
For security issues see [SECURITY.md](SECURITY.md).

Development was AI-assisted under the direction of kntbr-01, who defined the
requirements, reported issues and personally performed the desktop validation.
The project is independent and is not affiliated with any upstream project.
