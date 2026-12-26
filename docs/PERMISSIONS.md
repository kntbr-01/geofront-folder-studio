# Permissions / Permisos

The same descriptor-based policy applies to package paths within HOME,
XDG ancestors, selected eligible directories, and ordinary .directory
metadata. Modes such as 0775 and 0664 are accepted only when the owner is
the current user and any write-enabled group is demonstrably that user's
exclusive local primary group. Local account records, NSS, credentials
and ACL accessibility are checked; a matching UID/GID alone is insufficient.
Unsupported or unknown ACLs, additional users, ambiguous identities,
world write, links and foreign mounts block access. The proof is not
persisted across operations.

GEOFRONT's installed program, journal, backups, collection, locks and
icon store remain private (directory 0700, files 0600/0700 as appropriate).
Managed menu files are not group/world writable. Existing permissions
are not silently altered. The only narrowly scoped menu repair may restore
the execute permission of the exact verified own menu after confirmation.

Los permisos 775 y 664 son compatibles con umask 002 cuando el grupo
primario privado se demuestra. No basta con que el grupo no liste
miembros. Si hay ACL de acceso/default o identidades ambiguas, se rechaza
la operación. Los datos internos no reciben la excepción. Los metadatos
originales se conservan; si un respaldo contiene permisos o ACL ahora
inseguros, la restauración se detiene y el respaldo permanece intacto.

Diagnóstico de solo lectura / Read-only diagnostics:

    sh diagnostico.sh --xdg
    sh diagnostico.sh --paquete

No chmod recursivo, sudo, chown, ni eliminación del journal. Examinar los
detalles técnicos y acordar una solución manual específica y reversible
si hace falta. Para el paquete, una nueva extracción en una carpeta
ordinaria privada de HOME puede ser una alternativa sin tocar la original.
