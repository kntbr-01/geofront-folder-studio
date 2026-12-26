"""Formas y pictogramas originales. Render SVG determinista, sin sistema gráfico."""
from __future__ import annotations
from dataclasses import dataclass
import re
from .raster import IconError

# Cada forma define el dorso y frente en un lienzo 128 x 128; las diferencias
# son geométricas, no simplemente cambios de color.
SHAPES = {
 "clasica": ("Clásica","M8 32Q8 23 17 23H44L58 35H113Q120 35 120 43V103Q120 110 112 110H15Q8 110 8 103Z",
             "M8 50Q8 42 16 42H112Q120 42 120 50V103Q120 110 112 110H16Q8 110 8 103Z", 64,76,34),
 "redondeada": ("Redondeada","M8 40Q8 22 25 22H43Q52 22 59 34H100Q120 34 120 54V89Q120 110 99 110H28Q8 110 8 90Z",
                "M8 62Q8 44 26 44H102Q120 44 120 62V89Q120 110 99 110H28Q8 110 8 90Z",64,77,34),
 "minimal": ("Minimal","M10 28H50L60 39H118V106H10Z","M10 44H118V106H10Z",64,75,32),
 "recortada": ("Recortada","M9 33V24H47L60 37H119V97L106 110H9Z",
               "M9 48L20 41H119V94L103 110H9Z",64,76,35),
 "archivo": ("Archivo","M8 27Q8 22 13 22H115Q120 22 120 27V108H8Z",
             "M8 44H120V108H8Z",64,77,31),
 "tecnica": ("Técnica","M8 31L17 22H52L64 34H108L120 46V100L110 110H8Z",
              "M8 48L22 40H108L120 52V99L110 110H8Z",64,76,33),
 "sobre": ("Sobre","M8 29H120V105Q120 111 114 111H14Q8 111 8 105Z",
           "M8 44H120V105Q120 111 114 111H14Q8 111 8 105Z",64,85,27),
 "vertical": ("Vertical","M28 11H78L101 33V115Q101 119 97 119H28Q23 119 23 114V17Q23 11 28 11Z",
              "M23 41H101V114Q101 119 96 119H28Q23 119 23 114Z",62,81,35),
}
PALETTE = {"ambar":"#E7AD50","naranja":"#E88C4B","rojo":"#D6686C","violeta":"#B286C4",
           "azul":"#748FDB","cian":"#57A7CD","menta":"#67B39A","verde":"#8CA66D",
           "grafito":"#8A959D","blanco":"#E3E3DF","carmesi":"#BC2E3A"}
# Símbolos de trazo propio (24 × 24); el renderizador adapta color y escala.
SYMBOLS = {
 "ninguno": ("Ninguno",""),
 "foto": ("Fotografía",'<rect x="2" y="5" width="20" height="15" rx="2"/><circle cx="7.5" cy="10" r="1.5"/><path d="M3 18L10 12L13 15L17 10L21 15"/>'),
 "documentos": ("Documentos",'<path d="M5 2H15L20 7V22H5ZM15 2V7H20M8 12H17M8 16H17"/>'),
 "musica": ("Música",'<path d="M9 17V5L21 3V15M9 9L21 7"/><ellipse cx="6" cy="18" rx="3" ry="2.5"/><ellipse cx="18" cy="16" rx="3" ry="2.5"/>'),
 "juegos": ("Juegos",'<path d="M6 6H18Q21 6 22 12L23 18Q22 21 19 19L15 15H9L5 19Q2 21 1 18L2 12Q3 6 6 6ZM5 11H11M8 8V14"/><circle cx="17" cy="10" r="1"/><circle cx="20" cy="13" r="1"/>'),
 "codigo": ("Código",'<path d="M8 5L2 12L8 19M16 5L22 12L16 19M14 3L10 21"/>'),
 "archivo": ("Archivo",'<rect x="3" y="7" width="18" height="14" rx="2"/><rect x="2" y="3" width="20" height="5" rx="1"/><path d="M9 12H15"/>'),
 "favorito": ("Favorito",'<path d="M12 2L15 8.5L22 9.5L17 14.5L18.3 22L12 18.5L5.7 22L7 14.5L2 9.5L9 8.5Z"/>'),
 "casa": ("Casa",'<path d="M2 11L12 2L22 11M5 9V22H19V9M10 22V15H14V22"/>'),
 "nube": ("Nube",'<path d="M5 19H19Q23 19 23 15Q23 11 19 11H18Q18 4 11 4Q6 4 5 10Q1 10 1 15Q1 19 5 19Z"/>'),
 "video": ("Vídeo",'<rect x="2" y="4" width="20" height="16" rx="2"/><path d="M9 8L16 12L9 16Z"/>'),
 "libro": ("Libro",'<path d="M12 6Q7 3 2 4V20Q7 19 12 22Q17 19 22 20V4Q17 3 12 6V22"/>'),
 "candado": ("Candado",'<rect x="4" y="10" width="16" height="12" rx="2"/><path d="M8 10V6Q8 2 12 2Q16 2 16 6V10M12 15V18"/>'),
 "gfs": ("GEOFRONT",'<path d="M19 6A9 9 0 1 0 19 18V12H12"/>'),
}
HEX = re.compile(r"#[0-9a-fA-F]{6}\Z")

def color_value(value: str) -> str:
    # Compatibilidad de lectura con ajustes/catalogos 0.x. Sin diseño ni recurso de terceros.
    if value.lower()=="nerv":
        value="carmesi"
    value=PALETTE.get(value.lower(),value)
    if not HEX.fullmatch(value):
        raise IconError("Color inválido: usa un nombre de paleta o #RRGGBB.")
    return value.upper()

def _rgb(col: str) -> tuple[int,int,int]:
    return tuple(int(col[i:i+2],16) for i in (1,3,5))

def tint(col: str, f: float) -> str:
    return "#"+"".join(f"{round(v+(255-v)*f if f>=0 else v*(1+f)):02X}" for v in _rgb(col))

def _lum(col: str) -> float:
    return sum(k*(v/255/12.92 if v/255<=.04045 else ((v/255+.055)/1.055)**2.4) for v,k in zip(_rgb(col),(.2126,.7152,.0722)))

def contrast(col: str) -> str:
    lum=_lum(col)
    return "#171B20" if (lum+0.05)/(.01+0.05)>1.05/(lum+0.05) else "#FFFFFF"

@dataclass(frozen=True)
class Design:
    shape: str = "clasica"
    color: str = "ambar"
    symbol: str = "ninguno"
    symbol_color: str = "auto"

    def svg(self) -> bytes:
        if self.shape not in SHAPES or self.symbol not in SYMBOLS:
            raise IconError("Forma o símbolo desconocido (consulta catalog).")
        col=color_value(self.color)
        title,back,front,x,y,size=SHAPES[self.shape]
        front_top=tint(col,.17)
        front_bottom=tint(col,-.18)
        ink=contrast(col) if self.symbol_color=="auto" else color_value(self.symbol_color)
        details=""
        if self.shape=="archivo":
            details=f'<rect x="7" y="37" width="114" height="15" rx="2" fill="{tint(col,-.27)}"/><rect x="44" y="23" width="40" height="6" rx="2" fill="{tint(col,.42)}"/>'
        elif self.shape=="tecnica":
            details=f'<path d="M17 56V93L24 100H40M111 55V92L104 100H88" fill="none" stroke="{tint(col,-.44)}" stroke-width="2"/><path d="M25 51H35M39 51H44" fill="none" stroke="{tint(col,.48)}" stroke-width="2"/>'
        elif self.shape=="sobre":
            details=f'<path d="M8 44L64 70L120 44" fill="{tint(col,.13)}" stroke="{tint(col,-.3)}" stroke-width="2" stroke-linejoin="round"/>'
        elif self.shape=="vertical":
            details=f'<path d="M78 11V33H101" fill="{tint(col,.4)}" stroke="{tint(col,-.3)}" stroke-width="1"/><rect x="30" y="31" width="35" height="5" rx="2" fill="{tint(col,.35)}"/>'
        elif self.shape=="minimal":
            details=f'<path d="M13 46H115" stroke="{tint(col,.37)}" stroke-width="2"/>'
        scale=size/24
        glyph=""
        if self.symbol!="ninguno":
            glyph=f'<g transform="translate({x-size/2:g} {y-size/2:g}) scale({scale:.6g})" fill="none" stroke="{ink}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round">{SYMBOLS[self.symbol][1]}</g>'
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="128" height="128" viewBox="0 0 128 128">'
                f'<title>GEOFRONT · {title} · {SYMBOLS[self.symbol][0]}</title>'
                f'<defs><linearGradient id="frente" x1="0%" y1="0%" x2="0%" y2="100%"><stop offset="0" stop-color="{front_top}"/><stop offset="1" stop-color="{front_bottom}"/></linearGradient></defs>'
                f'<path d="{back}" fill="{tint(col,-.32)}"/>'
                f'<path d="{front}" fill="url(#frente)" stroke="{tint(col,.26)}" stroke-width="1.3" stroke-linejoin="round"/>'
                f'{details}{glyph}</svg>').encode("utf-8")
