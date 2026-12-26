# Test results / Resultados de pruebas — 1.0.0

- Base 0.5.2: 370 automated tests; real KDE validation on CachyOS and
  minimal Kubuntu 26.04.1 LTS; clean install/update, reboot, restoration and
  15/15 fictional content files per validation bank intact (SHA-256,
  identity, permissions and metadata). No personal logs included.
- Earlier Spanish-only 1.0.0 review: **374 tests, 374 passed, no failures or skips**.
  The four additional tests verify versioned installation/accesses,
  recognition of 0.5.2, identical old/new colour rendering and compatibility
  of previously stored colour keys and favourites.
- Execution environment: Debian 13, ext4, Python 3.13, Qt 5.15.15
  and PyQt 5.15.11, offscreen. Account database fixtures and ACL tests
  use synthetic homes. This is a regression of 1.0.0, not a KDE6/Btrfs
  reboot test of 1.0.0. Actual desktop checks have since been repeated using
  [VALIDATION.md](VALIDATION.md); see the separate result below.

The release contains synthetic test source only; no logs from personal
machines, imported icons, journal, configuration, or pre-existing test bank.

## Final bilingual 1.0.0

- **397 automated tests** (374 previous + 23 ES/EN and diagnostic regressions).
- Includes language detection/override, placeholder consistency, read-only
  diagnostics, safe private preference persistence, corrupt/symlink/group-writable
  preference rejection, live switching with original selection revisions,
  mode confirmation, history display, layout and Qt common buttons, both
  installer languages, uninstall/reinstall and restoration across languages.
- Eight actual offscreen Qt screenshots: editor, installer, library and
  language settings in each language. All reviewed at their saved resolutions.
- The bilingual extracted candidate ZIP repeated the whole-install test
  below with the same 0775/0664 fixture layout, switching the editor ES/EN;
  the English preference survived uninstall/reinstall, 12 operations and
  the favorite remained, and 15/15 plus four content files were unchanged.
- The actual 0.5.2 ZIP update was repeated against this bilingual candidate,
  with the new language preference isolated from the existing settings.
  Original icon restoration succeeded and 116 prior program files and
  both old shortcuts were unchanged.
- Local Qt 5 offscreen checks are not a substitute for live Plasma 6/Qt 6
  validation or a real Btrfs reboot. See VALIDATION.md for final checks on
  CachyOS and Kubuntu. Native system dialogs and external OS/Qt diagnostic
  text may follow their own locale; machine-readable historic output is unchanged.

## Whole-ZIP integration (earlier review and bilingual repetition)

An extracted 1.0.0 ZIP was exercised with HOME 0750, ancestors XDG 0775,
package directories 0775, ordinary files 0664 and umask 0002. The real Qt
manager installed the package, its desktop entry validated, the installed
editor opened independently, and the menu controller prepared selected
local folders. Laboratory and restricted Beta apply/restore preserved
four ordinary documents plus all 15 integrity-bank files, original .directory
metadata (0664 and non-ACL xattr), favourite and 12 operations. Removing/
reinstalling the context menu and uninstalling/reinstalling the program
preserved the data; package and XDG permissions remained unchanged.

A separate isolated update used the actual 0.5.2 ZIP, left an icon active
and a named favourite with the old serialised colour key, then installed
1.0.0. The favourite rendered identically; the icon was restored from
0.5.2's journal. All **116 previous installed program files** remained
SHA-256 identical, and both old accesses remained intact after removing
1.0.0.

In this development executor the owner of system account files is remapped
to an unprivileged identity. The unmodified group proof fails closed there.
Only in the isolated integration harness the trusted-file origin check
was substituted with the actual contents/metadata of the local account
files; NSS, credential checks, permission modes and ACLs were exercised.
No such substitution is shipped. The original security checks and
persistent identity code remain unchanged (except error-message wording).
Both isolated integration checks used Qt5 offscreen. The separate live
desktop validation is recorded below.

## Privacy and packaging

The package was built from an explicit allow-list of 0.5.2 source and
original assets, with new bilingual docs and freshly generated fictional
screenshots. No historic captures, raw validation logs, personal paths,
local favourites, journal, backups or generated bank are included.
PNG metadata was checked for text/EXIF chunks. The old colour-key mapping
has no external imagery; existing local settings remain readable.

## Real desktop validation — 2026-12-26 / Validación real

The maintainer validated the bilingual candidate ZIP on CachyOS (real KDE,
update from 0.5.2) and minimal Kubuntu 26.04.1 LTS (clean KDE VM).

| Check | CachyOS | Kubuntu |
| --- | --- | --- |
| Candidate ZIP SHA-256 | Pass | Pass |
| Installation | Upgrade from 0.5.2 | Clean installation |
| ES/EN editor switching | Pass | Pass |
| Previous favourite/history | Preserved (84 baseline) | Not applicable (fresh install) |
| Apply to three selected folders | 3 changes, 0 issues | 3 changes, 0 issues |
| Bank integrity after apply | 15/15 | 15/15 |
| Reboot; icons still present | Pass; English preference retained | Pass |
| Restore originals | Pass, 90 total historical operations | Pass |
| Bank integrity after restore | 15/15 | 15/15 |

The Kubuntu verifier reported access-time changes associated with external
reads of images/metadata, but explicitly passed SHA-256, identity and the
required metadata checks. No personal logs or screenshots are distributed.
No claim of universal filesystem or desktop support is made.

El mantenedor realizó las pruebas en ambos entornos. Se comprobó el ZIP,
instalación, cambio de idioma, aplicación, reinicio, restauración y
conservación de 15/15 archivos en cada banco ficticio. Los avisos de atime
en Kubuntu no implicaron modificaciones del contenido.

The locally tested candidate SHA-256 was `eb174d8ae39ec7b581957263922686e5f49b2bcac746905e79f6ca08f14e82e2`.
For the public package only documentation and the internal checksum manifest
were updated; all program source, tests, scripts, artwork and UI captures
remain byte-for-byte identical. The public ZIP has its own accompanying
SHA-256 checksum.
