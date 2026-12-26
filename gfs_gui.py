#!/usr/bin/env python3
"""Punto de entrada gráfico."""
import sys
from gfs.i18n import initialize, tr, detail
initialize()
try:
    from gfs.gui import main
except ImportError as exc:
    print(tr("No se pudo cargar Qt: {0}. Ejecuta iniciar.sh.",detail(exc)), file=sys.stderr)
    sys.exit(1)
if __name__ == "__main__":
    sys.exit(main())
