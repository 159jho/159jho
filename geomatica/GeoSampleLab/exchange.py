# SPDX-License-Identifier: GPL-3.0-or-later
"""Intercambio de puntos en GeoJSON (RFC 7946) y KMZ (KML 2.2)."""
from html import escape
from itertools import islice
import json
import math
from pathlib import Path
import struct
from xml.parsers import expat
from xml.sax.saxutils import escape as xml, quoteattr
from zipfile import ZipFile, ZIP_DEFLATED
import zlib
from osgeo import osr
from .exports import kind

from .common import METHOD as _METHOD, color
_FIELD = {'point_id':'Punto','cluster_id':'Estrato','class_name':'Cobertura',
          'parent_id':'Sitio','sub_id':'Toma','method':'Diseño','label_stat':'Revisión',
          'ref_source':'Referencia','notes':'Notas','depth_from':'Desde (cm)','depth_to':'Hasta (cm)',
          'x_coord':'X original','y_coord':'Y original','crs':'SRC original'}
_STATUS = {'pending':'Pendiente','verified':'Verificada','review':'Dudosa','discarded':'Descartada'}

def _rows(points, wkt):
    """Convierte en lotes acotados. En ambos SRC se fija explícitamente el orden X,Y."""
    source = osr.SpatialReference()
    dest = osr.SpatialReference()
    if source.ImportFromWkt(wkt) != 0 or dest.ImportFromEPSG(4326) != 0:
        raise ValueError('No se pudo obtener la transformación a WGS 84.')
    for s in (source, dest):
        s.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    transform = osr.CoordinateTransformation(source, dest)
    it = iter(points)
    while True:
        chunk = list(islice(it,1024))
        if not chunk:
            return
        coords = [(float(p['x_coord']),float(p['y_coord'])) for p in chunk]
        if any(not (math.isfinite(x) and math.isfinite(y)) for x,y in coords):
            raise ValueError('Hay coordenadas de origen no finitas.')
        converted = transform.TransformPoints(coords)
        if len(converted) != len(chunk):
            raise ValueError('Cantidad incorrecta de puntos transformados.')
        for p,xyz in zip(chunk,converted):
            lon,lat = xyz[:2]
            if not (-180 <= lon <= 180 and -90 <= lat <= 90):
                raise ValueError('Coordenadas WGS 84 fuera de rango. Compruebe el SRC de origen.')
            attrs = {}
            for key,value in p.items():
                if hasattr(value,'item'):
                    value = value.item()
                if isinstance(value,float) and not math.isfinite(value):
                    raise ValueError('Valor no finito en '+key)
                attrs[key] = value
            yield attrs,lon,lat

def _dump(v):
    return json.dumps(v,ensure_ascii=False,allow_nan=False,separators=(',',':'))

def _json(path, points, wkt, stem):
    with path.open('x',encoding='utf-8',newline='\n') as f:
        f.write('{"type":"FeatureCollection","name":'+_dump(stem)+',"features":[\n')
        for i,(attr,lon,lat) in enumerate(_rows(points,wkt)):
            feature={'type':'Feature','id':str(attr.get('point_id') or i+1),
                     'geometry':{'type':'Point','coordinates':[lon,lat]},'properties':attr}
            if i:f.write(',\n')
            f.write(_dump(feature))
        f.write('\n]}\n')
    # El escritor reserva una línea por entidad. Verificar en memoria acotada.
    with path.open(encoding='utf-8') as f:
        if not f.readline().startswith('{"type":"FeatureCollection",'):raise IOError('GeoJSON incompleto.')
        for i in range(len(points)):
            line=f.readline().rstrip()
            if line.endswith(',') != (i<len(points)-1):
                raise IOError('Cantidad de puntos GeoJSON incorrecta.')
            obj=json.loads(line[:-1] if line.endswith(',') else line)
            if obj['geometry']['type']!='Point' or len(obj['geometry']['coordinates'])!=2:
                raise IOError('Geometría GeoJSON inválida.')
        if f.read().strip()!=']}':raise IOError('Falta el cierre del documento GeoJSON.')

def _dot(group,sub):
    """Símbolo PNG integrado. Las tomas auxiliares llevan una corona ocre."""
    def part(code,b):
        return struct.pack('>I',len(b))+code+b+struct.pack('>I',zlib.crc32(code+b))
    rgb = bytes.fromhex(color(group)[1:])
    ring = b'\xff\xff\xff' if not sub else b'\xff\xba\x56'
    buf = bytearray()
    for y in range(40):
        buf.append(0)
        for x in range(40):
            d=math.hypot(x-19.5,y-19.5)
            buf.extend(rgb if d<12 else ring if d<16 else b'\x11\x2c\x3e')
            buf.append(int(min(1,max(0,19.5-d))*255))
    return (b'\x89PNG\r\n\x1a\n'+part(b'IHDR',struct.pack('>IIBBBBB',40,40,8,6,0,0,0))+
            part(b'IDAT',zlib.compress(bytes(buf)))+part(b'IEND',b''))

def _style_key(p):
    return (int(p.get('cluster_id') or 0),int(p.get('sub_id') or 1)>1)

def _sid(group,sub):
    return 'p%d_%d'%(group,int(sub))

def _popup(attr,lon,lat):
    rows=[]
    for key,caption in _FIELD.items():
        value=attr.get(key)
        if value in (None,''):continue
        if key=='method':value=_METHOD.get(value,value)
        if key=='label_stat':value=_STATUS.get(value,value)
        if key=='cluster_id':value='E%02d'%int(value) if int(value) else 'Sin estratos'
        if key in ('x_coord','y_coord'):value=f'{value:.3f}'
        rows.append('<tr><th align="left">'+caption+'</th><td>'+escape(str(value))+'</td></tr>')
    return ('<table cellpadding="3">'+''.join(rows)+'</table>'+
            f'<p>WGS 84 · Latitud {lat:.7f} · Longitud {lon:.7f}</p>')

def _kmz(path,points,wkt,stem,fields):
    styles=sorted({_style_key(p) for p in points})
    with ZipFile(path,'x',compression=ZIP_DEFLATED,compresslevel=6) as z:
        with z.open('doc.kml','w') as out:
            def write(txt):
                out.write(txt.encode('utf-8'))
            write('<?xml version="1.0" encoding="UTF-8"?>\n<kml xmlns="http://www.opengis.net/kml/2.2"><Document>')
            write('<name>'+xml(stem)+'</name>')
            for group,sub in styles:
                sid=_sid(group,sub)
                size=.46 if sub else .84
                write(f'<Style id="{sid}"><IconStyle><scale>{size}</scale><Icon><href>icons/{sid}.png</href></Icon>'
                      '<hotSpot x="0.5" y="0.5" xunits="fraction" yunits="fraction"/></IconStyle>'
                      '<LabelStyle><scale>0</scale></LabelStyle></Style>')
            write('<Schema name="Muestreo" id="datos">')
            for field in fields:
                t={'int':'int','float':'double','str':'string'}[kind(field)]
                write('<SimpleField name='+quoteattr(field)+' type="'+t+'"><displayName>'+
                      xml(_FIELD.get(field,field))+'</displayName></SimpleField>')
            write('</Schema>\n')
            for i,(attr,lon,lat) in enumerate(_rows(points,wkt)):
                label=str(attr.get('point_id') or i+1)
                if attr.get('class_name'):label+=' · '+str(attr['class_name'])
                sid=_sid(*_style_key(attr))
                data=['<Placemark><name>',xml(label),'</name><description>',xml(_popup(attr,lon,lat)),
                      '</description><styleUrl>#',sid,'</styleUrl><ExtendedData><SchemaData schemaUrl="#datos">']
                for key,val in attr.items():
                    if val is not None:
                        data.extend(['<SimpleData name=',quoteattr(key),'>',xml(str(val)),'</SimpleData>'])
                data.extend(['</SchemaData></ExtendedData><Point><coordinates>',f'{lon:.12f},{lat:.12f}',
                             '</coordinates></Point></Placemark>\n'])
                write(''.join(data))
            write('</Document></kml>')
        for group,sub in styles:
            z.writestr('icons/'+_sid(group,sub)+'.png',_dot(group,sub))
    # Independiente de la disponibilidad de LIBKML en el equipo del usuario.
    with ZipFile(path) as z:
        count={'Placemark':0,'Point':0,'coordinates':0}
        def seen(tag,attrs):
            if tag in count:count[tag]+=1
        parser=expat.ParserCreate()
        parser.StartElementHandler=seen
        with z.open('doc.kml') as stream:
            try:parser.ParseFile(stream)
            except expat.ExpatError as e:raise ValueError('El texto contiene caracteres incompatibles con KML. Revise las etiquetas y notas.') from e
        if set(count.values())!={len(points)}:raise IOError('El conteo de puntos KMZ es incorrecto.')
        for group,sub in styles:
            if not z.read('icons/'+_sid(group,sub)+'.png').startswith(b'\x89PNG'):
                raise IOError('El símbolo de estrato no se pudo recuperar.')

def _gpx(path, points, wkt):
    """Waypoints GPX 1.1 con campos de origen en una extensión de espacio propio."""
    with path.open('x',encoding='utf-8') as out:
        out.write('<?xml version="1.0" encoding="UTF-8"?>\n'
                  '<gpx version="1.1" creator="GeoSampleLab" xmlns="http://www.topografix.com/GPX/1/1" '
                  'xmlns:gsl="urn:geosamplelab:1">\n')
        for i,(attrs,lon,lat) in enumerate(_rows(points,wkt),1):
            ident=xml(str(attrs.get('point_id') or i))
            desc=xml(str(attrs.get('class_name') or attrs.get('method') or 'Muestra'))
            out.write(f'<wpt lat="{lat:.11f}" lon="{lon:.11f}"><name>{ident}</name><desc>{desc}</desc><extensions>')
            for key,val in attrs.items():
                if val is not None:
                    out.write('<gsl:field name='+quoteattr(key)+'>'+xml(str(val))+'</gsl:field>')
            out.write('</extensions></wpt>\n')
        out.write('</gpx>')
    from xml.etree.ElementTree import iterparse
    seen=0
    for _,node in iterparse(str(path)):
        if node.tag=='{http://www.topografix.com/GPX/1/1}wpt':
            seen+=1
        node.clear()
    if seen!=len(points):
        raise IOError('GPX incompleto.')

def export_exchange(folder,points,wkt,stem,fields,fmt):
    if fmt=='gpx':
        _gpx(Path(folder)/(stem+'.gpx'),points,wkt)
    elif fmt=='json':
        _json(Path(folder)/(stem+'.json'),points,wkt,stem)
    elif fmt=='kmz':
        _kmz(Path(folder)/(stem+'.kmz'),points,wkt,stem,fields)
    else:
        raise ValueError('Formato desconocido.')
