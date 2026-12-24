# SPDX-License-Identifier: GPL-3.0-or-later
"""Reanudación local del etiquetado. Solo JSON de datos o una capa de puntos."""
import base64
import json
import math
import os
import tempfile
from pathlib import Path
from osgeo import ogr, osr
from .common import VERSION
from .trace import plain

FIELDS=('class_id','class_name','ref_source','confidence','sample_set','notes','label_stat')
OPTIONS={'label_stat':('pending','verified','review','discarded'),
         'sample_set':('pending','training','evaluation'),
         'ref_source':('','field','photo','reference','other'),
         'confidence':('','high','medium','low')}

def atomic_json(path,data):
    path=Path(path)
    path.parent.mkdir(exist_ok=True,parents=True)
    temp=None
    try:
        with tempfile.NamedTemporaryFile(dir=str(path.parent),delete=False,mode='w',encoding='utf-8') as f:
            temp=Path(f.name)
            json.dump(plain(data),f,ensure_ascii=False,allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        temp.replace(path)
    finally:
        if temp is not None:temp.unlink(missing_ok=True)

def store_header(path,header):
    if not any(header.values()):
        Path(path).unlink(missing_ok=True)
        return
    atomic_json(path,dict(header,logo=base64.b64encode(header.get('logo') or b'').decode('ascii')))

def load_header(path):
    if not Path(path).is_file():return {}
    from .report_header import header_data,measure_header
    data=json.loads(Path(path).read_text(encoding='utf-8'))
    data['logo']=base64.b64decode(data.get('logo',''),validate=True) or None
    measure_header(header_data({'header':data}))
    return data

def checkpoint(path,r):
    atomic_json(path,dict(schema='GSL/labels/1',version=VERSION,wkt=r['wkt'],points=r['points'],
                          features=r.get('features',[]),demo=bool(r.get('demo') or r.get('_report_map',{}).get('demo'))))

def _read_vector(path):
    ds=ogr.Open(str(path),0)
    if ds is None or ds.GetLayerCount()!=1:
        raise ValueError('El archivo debe contener una única capa de puntos M1.')
    layer=ds.GetLayer(0)
    sr=layer.GetSpatialRef()
    if sr is None or not sr.IsProjected():
        raise ValueError('Se necesita el archivo de puntos M1 en el SRC proyectado original.')
    rows=[]
    for feat in layer:
        geo=feat.GetGeometryRef()
        if not geo or ogr.GT_Flatten(geo.GetGeometryType())!=ogr.wkbPoint:
            raise ValueError('Solo se admiten puntos individuales.')
        item=dict(feat.items())
        if math.hypot(float(item['x_coord'])-geo.GetX(),float(item['y_coord'])-geo.GetY())>.001:
            raise ValueError('La posición y los atributos X/Y de un punto no coinciden.')
        rows.append(item)
    return {'points':rows,'wkt':sr.ExportToWkt()}

def restore(path):
    path=Path(path)
    if path.suffix.lower() in ('.gpkg','.shp'):
        data=_read_vector(path)
    else:
        data=json.loads(path.read_text(encoding='utf-8-sig'))
        if data.get('schema')!='GSL/labels/1':
            raise ValueError('Elija una sesión de etiquetas .gsl.json o puntos M1 en GPKG o SHP.')
    rows=data['points']
    sr=osr.SpatialReference()
    if (sr.ImportFromWkt(data['wkt']) or not sr.IsProjected() or
            abs(sr.GetLinearUnits()-1)>1e-6 or not rows):
        raise ValueError('La sesión debe contener puntos y un SRC proyectado en metros.')
    ids=set()
    codes={}
    names={}
    for p in rows:
        p['point_id']=str(p.get('point_id') or '').strip()
        if not all(k in p for k in FIELDS) or not p.get('point_id') or p['point_id'] in ids:
            raise ValueError('Los puntos necesitan identificadores únicos y los campos de etiquetado de M1.')
        ids.add(p['point_id'])
        for k in ('x_coord','y_coord'):
            try:p[k]=float(p.get(k))
            except (TypeError,ValueError):raise ValueError('Coordenada no válida.') from None
            if not math.isfinite(p[k]):raise ValueError('Coordenada no válida.')
        code=p.get('cluster_id')
        if isinstance(code,bool) or not isinstance(code,(int,float)) or not (1<=code<=2147483647 and code==int(code)):
            raise ValueError('Se requiere un estrato entero positivo de 32 bits.')
        p['cluster_id']=int(code)
        for k in FIELDS:
            p[k]=str(p[k] or '').strip()
            if k in OPTIONS and p[k] not in OPTIONS[k]:
                raise ValueError('Revise el valor de '+k+' en '+str(p['point_id']))
        if p['label_stat']=='verified':
            a,b=p['class_id'].casefold(),p['class_name'].casefold()
            if not (a and b and p['ref_source']) or codes.setdefault(a,b)!=b or names.setdefault(b,a)!=a:
                raise ValueError('La clase verificada tiene datos incompletos o contradictorios.')
        elif p['sample_set']!='pending':
            raise ValueError('Solo se admiten asignaciones de uso en etiquetas verificadas.')
    return dict(module=1,wkt=data['wkt'],points=rows,demo=data.get('demo',False),features=data.get('features',[]))
