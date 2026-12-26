"""Textos de ayuda. Nunca deciden si se autoriza una operación."""
from __future__ import annotations
from .i18n import tr, detail, initialize, language, preference, save_preference
import errno

def friendly_error(error):
    raw=str(error)
    word=raw.casefold()
    if "directorio xdg inseguro" in word:
        tip=tr('No se ha podido demostrar que los permisos de una carpeta XDG sean seguros. No se cambiarán permisos automáticamente. Abre Información técnica para conocer la ruta y el motivo; consulta la guía de permisos 1.0.0 antes de actuar.')
    elif "no se han cambiado sus permisos" in word:
        tip=tr('No se ha podido demostrar que los permisos de esta ruta sean seguros. GEOFRONT no modificará sus permisos. Consulta Información técnica y la guía de permisos 1.0.0. No uses sudo ni desactives la protección.')
    elif any(x in word for x in ("conflicto","cambió","cambiaron","sustitu","desplaz","identidad","pendiente")):
        tip=tr('La carpeta o su icono cambió, o hay una operación pendiente. No fuerces el cambio. Revisa el historial y vuelve a seleccionar la carpeta.')
    elif any(x in word for x in ("enlace","montaje","remoto","red","fuera de home","xdg","reservad","sistema de archivos","no mezcles","ocult")):
        tip=tr('El destino no cumple las restricciones de seguridad. Prueba con una carpeta local de prueba de tu usuario, sin enlaces ni montajes externos.')
    elif isinstance(error,PermissionError) or any(x in word for x in ("permiso","propietario","pertenece","modificable","sudo/root","administrador")):
        tip=tr('No tienes acceso seguro a este elemento. Elige otro de tu usuario; no ejecutes GEOFRONT con sudo.')
    elif isinstance(error,FileNotFoundError) or any(x in word for x in ("no existe","no disponible","no such file","no encontrado")):
        tip=tr('No se encuentra un archivo o carpeta necesaria. Comprueba que sigue en su ubicación y vuelve a elegirlo.')
    elif any(x in word for x in ("svg","png","ico","imagen","color inválido","icono inválido","formato")):
        tip=tr('No se pudo leer o validar el recurso. Usa un SVG, PNG o ICO local válido, o elige un diseño de la biblioteca.')
    elif any(x in word for x in ("ya existe","sobrescribe","ajeno","manifiesto","alterado","modificada","incompleto","no reconocida")):
        tip=tr('Se ha detectado un elemento existente o modificado. No lo sobreescribas ni lo borres a mano. Revisa la versión o el nombre y prueba de nuevo.')
    else:
        tip=tr('No se pudo completar la operación. Revisa la información técnica y el historial antes de volver a intentarlo.')
    return tip,raw

def count_text(n):
    return tr('{0} carpeta seleccionada', n) if n==1 else tr('{0} carpetas seleccionadas', n)
