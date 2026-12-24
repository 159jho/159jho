# SPDX-License-Identifier: GPL-3.0-or-later
"""Escritura de un solo formato vectorial con GDAL/OGR y CSV UTF-8."""
import csv
import math
from pathlib import Path
from osgeo import ogr, osr

INTS = {'cluster_id','row','col','sub_id'}
FLOATS = {'x_coord','y_coord','dist_cent','depth_from','depth_to'}


def kind(key):
    if key in INTS:
        return 'int'
    if key in FLOATS or (key.startswith('f') and key[1:].isdigit()):
        return 'float'
    return 'str'


def export_points(folder,points,wkt,stem='samples',fields=None,fmt='gpkg'):
    """Escribe en un directorio de preparación nuevo, sin sobrescrituras."""
    folder = Path(folder)
    folder.mkdir(parents=True,exist_ok=True)
    if not stem or any(x in stem for x in ('/','\\',':')) or stem in ('.','..'):
        raise ValueError("Nombre de producto no válido.")
    if fmt not in ('csv','shp','gpkg','json','kmz','gpx'):
        raise ValueError("Formato de vector no admitido.")
    fields = fields or (list(points[0]) if points else ['point_id','cluster_id','x_coord','y_coord'])
    if len(set(f.lower() for f in fields))!=len(fields):
        raise ValueError("Hay campos duplicados.")
    path = folder/(stem+'.'+fmt)
    if path.exists():
        raise FileExistsError(str(path))
    if fmt in ('json','kmz','gpx'):
        from .exchange import export_exchange
        export_exchange(folder,points,wkt,stem,fields,fmt)
        return
    if fmt=='csv':
        with path.open('x',encoding='utf-8-sig',newline='') as f:
            writer = csv.DictWriter(f,fieldnames=fields)
            writer.writeheader()
            writer.writerows(points)
        return
    if fmt=='shp':
        if any((folder/(stem+'.'+e)).exists() for e in ('dbf','shx','cpg','prj')):
            raise FileExistsError("Ya hay archivos auxiliares de esta capa.")
        if len(fields)>255 or any(len(f.encode('utf8'))>10 for f in fields):
            raise ValueError("Los campos exceden los límites de Shapefile. Utilice GeoPackage.")
        for p in points:
            for f in fields:
                if kind(f)=='str' and len(str(p.get(f,'')).encode('utf8'))>254:
                    raise ValueError(f"El campo {f} supera 254 bytes. Elija GeoPackage o CSV para conservar todo el texto.")
    drv = ogr.GetDriverByName('GPKG' if fmt=='gpkg' else 'ESRI Shapefile')
    if drv is None:
        raise RuntimeError("No se encontró el controlador OGR para "+fmt)
    sr = osr.SpatialReference()
    if sr.ImportFromWkt(wkt)!=0:
        raise ValueError("Sistema de referencia no válido.")
    ds = drv.CreateDataSource(str(path))
    if ds is None:
        raise IOError("No se pudo crear "+str(path))
    lyr = feat = geom = None
    try:
        options = ['ENCODING=UTF-8'] if fmt=='shp' else []
        lyr = ds.CreateLayer(stem,sr,ogr.wkbPoint,options=options)
        if lyr is None:
            raise IOError("No se pudo crear la capa de puntos.")
        kinds = {f:kind(f) for f in fields}
        for f,t in kinds.items():
            typ = {'int':ogr.OFTInteger,'float':ogr.OFTReal,'str':ogr.OFTString}[t]
            fd = ogr.FieldDefn(f,typ)
            if fmt=='shp' and t=='str':
                width = max([1]+[len(str(p.get(f,'')).encode('utf8')) for p in points])
                fd.SetWidth(width)
            if lyr.CreateField(fd)!=0:
                raise IOError("No se pudo crear el campo "+f)
        if fmt=='gpkg' and lyr.StartTransaction()!=0:
            raise IOError("No se pudo iniciar la escritura en GeoPackage.")
        for p in points:
            x,y = float(p['x_coord']),float(p['y_coord'])
            if not (math.isfinite(x) and math.isfinite(y)):
                raise ValueError("Hay coordenadas no finitas.")
            feat = ogr.Feature(lyr.GetLayerDefn())
            geom = ogr.Geometry(ogr.wkbPoint)
            geom.AddPoint_2D(x,y)
            feat.SetGeometry(geom)
            for f,t in kinds.items():
                v = p.get(f)
                if v is None or v=='':
                    continue
                feat.SetField(f,int(v) if t=='int' else float(v) if t=='float' else str(v))
            if lyr.CreateFeature(feat)!=0:
                raise IOError("No se pudo escribir el punto "+str(p.get('point_id','')))
        if fmt=='gpkg' and lyr.CommitTransaction()!=0:
            raise IOError("No se pudo confirmar la exportación a GeoPackage.")
        if lyr.SyncToDisk() not in (None,0):
            raise IOError("Error al escribir el archivo vectorial.")
        ds.FlushCache()
    finally:
        feat = geom = lyr = ds = None
