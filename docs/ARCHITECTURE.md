# Architecture / Arquitectura

The release preserves the 0.5.2 design and persistent schemas.

| Component | Responsibility |
| --- | --- |
| gfs/gui.py, gfs/ui_controller.py | Qt Widgets editor, preview, scope/selection, confirmation and batch revalidation |
| gfs/setup_gui.py, bootstrap.py, installer.py | Qt/dependency diagnosis, per-user installation, manifest and versioned accesses |
| gfs/designs.py, gfs/svg.py, gfs/raster.py, gfs/icons.py | Original deterministic designs, bounded import, content-addressed resources |
| gfs/backend.py, gfs/beta.py | Descriptor-based Lab and restricted Beta transactions modifying only selected .directory |
| gfs/desktop_entry.py | Preserve non-Icon metadata and original bytes |
| gfs/xdg.py, gfs/xdg_permissions.py | HOME/XDG anchoring, ACLs, verified private group policy |
| gfs/identity.py, gfs/migration.py | Stable Linux filesystem/subvolume/object identity, historical journal review |
| gfs/profile.py | Private persistent preferences, named collection, favourites and preserved backups |
| gfs/context_menu.py, gfs/dolphin.py | Independent local URI arguments; no implicit changes; session D-Bus refresh |
| tests/, validar_contenido.py | Isolated regression tests and generated fictional integrity bank |

GEOFRONT does not use a server, telemetry, database service or bundled
runtime. It keeps XDG data private and does not change the global desktop
theme. Optional official dependency preparation uses the operating
system's package manager with separate consent. The Beta scope refuses
network mounts, external devices and symlinks. No recursive icon changes.

Operations are guarded by transient identity and stable identity, locked
journal and metadata snapshots. The engine distinguishes ordinary content
changes from external icon/identity conflicts. Interrupted operations can
remain pending for explicit review; they are not blindly overwritten.

The source-only version changes no on-disk schema. The old colour-key
alias resolves to the same RGB value. Prior program directories and access
names stay untouched. Do not run multiple versions simultaneously.

## Localization

`gfs/i18n.py` and `gfs/translations.py` provide the ES/EN display layer, separate from the engine. Language identifiers `auto`, `es`, `en` are stored in the XDG private `language.json` using the existing no-symlink/private-file checks and atomic writer. `lab`, `beta`, metadata, serialized status fields and library keys stay unchanged. Add catalog entries and test placeholder consistency to introduce a locale. KDE localized desktop entry names are deterministic and independent of the application override.
