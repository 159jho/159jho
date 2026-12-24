# SPDX-License-Identifier: GPL-3.0-or-later
"""Encabezado de una ejecución. Logotipos incrustados y tamaño de texto medido en puntos."""
from functools import lru_cache
from pathlib import Path
from io import BytesIO
import numpy as np
from matplotlib.textpath import TextToPath
from matplotlib.font_manager import FontProperties
from PIL import Image, ImageOps

BASE=Path(__file__).resolve().parent
INK='#122f45'
MUTED='#445f70'
TEAL='#00766e'

def prepare_logo(data):
    """Recibe los bytes elegidos. Limita la resolución interna sin cambiar el original."""
    if not data:return None
    try:
        stream=BytesIO(data) if isinstance(data,bytes) else str(data)
        with Image.open(stream) as im:
            if im.format not in ('PNG','JPEG') or im.width*im.height>24000000:
                raise ValueError('Elija un PNG o JPG de hasta 24 megapíxeles.')
            im=ImageOps.exif_transpose(im).convert('RGBA')
            im.thumbnail((1200,700),getattr(Image,'Resampling',Image).LANCZOS)
            return np.asarray(im).copy()
    except (OSError,TypeError,Image.DecompressionBombError) as e:
        raise ValueError('No se puede leer el logotipo. Utilice un PNG o un JPEG válido.') from e

@lru_cache(maxsize=1)
def plugin_logo():
    return prepare_logo(BASE/'icon.png')

def _font(size,bold):
    name='IBMPlexSans_700Bold.ttf' if bold else 'IBMPlexSans_400Regular.ttf'
    return FontProperties(fname=str(BASE/'font'/name),size=size)

def _write(f,x,y,s,size,bold=False,color=INK,align='left'):
    w,h=f.get_size_inches()*72
    props=dict(fontproperties=_font(size,bold),color=color,ha=align,va='top')
    # Mantener signos monetarios y fórmulas como texto literal.
    t=f.text(x/w,1-y/h,s,**props)
    if hasattr(t,'set_parse_math'):t.set_parse_math(False)
    return t

def _logo(f,im,x,y,w,h,right=False):
    fw,fh=f.get_size_inches()*72
    ih,iw=im.shape[:2]
    scale=min(w/iw,h/ih)
    actual_w=scale*iw;actual_h=scale*ih
    left=x+w-actual_w if right else x
    ax=f.add_axes([left/fw,1-(y+(h+actual_h)/2)/fh,actual_w/fw,actual_h/fh])
    ax.imshow(im,interpolation='lanczos',aspect='auto')
    ax.set_axis_off()

def _fit(content,width,sizes,maxlines,field,bold=False):
    """Ajuste por ancho real de fuente, sin recortar palabras o descartar el final."""
    if not content:return [],sizes[0]
    measure=TextToPath()
    for size in sizes:
        prop=_font(size,bold)
        def fits(v):return measure.get_text_width_height_descent(v,prop,ismath=False)[0] <= width-2
        rows=[];s=''
        for word in content.split():
            test=(s+' '+word).lstrip()
            if fits(test):
                s=test
            else:
                if s:rows.append(s)
                s=''
                for character in word:
                    if s and not fits(s+character):
                        rows.append(s);s=''
                    s+=character
            if len(rows)>maxlines:break
        if s:rows.append(s)
        if len(rows)<=maxlines:return rows,size
    raise ValueError('El campo «'+field+'» ocupa demasiado espacio en el informe. Acorte el texto.')

def header_data(config):
    info=config.get('header') or {}
    h={key:' '.join(str(info.get(key) or '').split()) for key in ('title','description','author')}
    h['logo']=prepare_logo(info.get('logo'))
    h['plugin']=plugin_logo()
    return h

def measure_header(h):
    left,right=34,561
    institutional=h['logo'] is not None
    x=92
    bound=right-101 if institutional else right
    width=bound-x
    title=h['title'] or 'GeoSampleLab'
    title_lines,ts=_fit(title,width,(16,15,14,13,12,11,10),3,'Título',True)
    author_lines,aus=_fit(h['author'],width,(9.5,9,8.5,8),2,'Autor')
    desc_lines,ds=_fit(h['description'],right-left,(9.3,9,8.5,8),3,'Descripción')
    return title_lines,ts,author_lines,aus,desc_lines,ds

def draw_header(f,h,section,caption,module,simulated,number):
    """Devuelve el desplazamiento vertical que requiere el contenido del informe."""
    from matplotlib.lines import Line2D
    fw,fh=f.get_size_inches()*72
    left,right=34,561
    def rule(y):
        f.add_artist(Line2D([left/fw,right/fw],[1-y/fh]*2,transform=f.transFigure,color=INK,lw=.85))
        f.add_artist(Line2D([left/fw,(left+38)/fw],[1-y/fh]*2,transform=f.transFigure,color=TEAL,lw=2))
    x=92
    institutional=h['logo'] is not None
    title_lines,ts,author_lines,aus,desc_lines,ds=measure_header(h)
    # Los tres elementos de la cabecera se alinean dentro de la misma franja.
    natural=len(title_lines)*ts*1.16+len(author_lines)*aus*1.2+(3 if author_lines else 0)
    band=max(43,natural)
    _logo(f,h['plugin'],left,15,46,band)
    if institutional:_logo(f,h['logo'],right-90,15,90,min(band,56),True)
    y=15+(band-natural)/2
    for s in title_lines:
        _write(f,x,y,s,ts,True);y+=ts*1.16
    if author_lines:
        y+=3
        for s in author_lines:
            _write(f,x,y,s,aus,False,TEAL);y+=aus*1.2
    y=15+band+6
    if desc_lines:
        for s in desc_lines:
            _write(f,left,y,s,ds,False,MUTED);y+=ds*1.25
        y+=5
    rule(y)
    y+=8
    _write(f,left,y,section,15.5 if h['title'] else 17.5,True,INK)
    if simulated:_write(f,right,y+3,'DATOS SIMULADOS',8,True,'#a95019','right')
    y+=23
    rows,cs=_fit(caption,right-left,(9.0,8.5,8),2,'Parámetros')
    for s in rows:
        _write(f,left,y,s,cs,False,MUTED);y+=cs*1.24
    # El rótulo de advertencia comienza en el punto 112 y el cuerpo en el 130.
    return max(0,y+3-112)
