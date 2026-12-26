# Security policy / Política de seguridad

## Supported release

1.0.x is the initial public line.
Older private builds are retained as rollback points, not a promise of
maintenance. KDE Plasma 6 / Dolphin on Linux is the target environment.

## Report privately

Do not post journals, backups, personal paths, imported icons, account
database contents, access tokens, or exploit details in public issues.
Use the repository's **Security → Report a vulnerability** private reporting
function. If the option is not visible, contact the maintainer (kntbr-01)
through GitHub to arrange a private channel; do not disclose the vulnerability
in a public issue or discussion. For ordinary bugs, use a redacted fictional
reproducer and exact version/distro.

Include the observed behaviour, expected behaviour, affected version,
filesystem, binding, a minimal fictional reproduction, and whether there
are pending operations. Do not send sensitive journal data unless a
private, agreed and minimised transfer is necessary.

## Safety model

- Never run GEOFRONT with elevated privileges; explicit system dependency
  preparation is separate, restricted to official packages, and optional.
- Default test mode; restricted normal mode after explicit per-session approval.
  Select only authorised local folders, never HOME itself.
- No network/external mounts, symlinks, hard-linked metadata or unknown
  persistent identity. Validate mount, owner, mode and ACL by descriptor.
  Group-write permitted only for an unambiguous proven private primary
  group; internal stores remain strictly private.
- Only .directory and a verified temporary in the selected folder; no
  recursive changes. Keep original bytes and metadata, journal, stable
  identity and revisions. Fail closed on external metadata conflicts,
  path replacement, unknown ACL, moved folders and interrupted operations.
- Import validation and bounds for SVG/PNG/ICO; no external SVG references.
- ZIP manifest is mandatory and checked before/during copy. SHA-256 is
  integrity, not a digital signature. Extract/run trusted archives only.
- History and backups can contain private paths and metadata; local only.
  Uninstall deliberately does not erase them or restore icons automatically.

No software can guarantee protection against other processes running as
the same account, administrator changes, compromised packages, failing
hardware or unsupported filesystems. Keep independent backups. Do not
change permissions or force a conflicting restoration. See
[RESTORATION.md](docs/RESTORATION.md).
