# SPDX-License-Identifier: GPL-3.0-or-later
"""Entrega selectiva de productos de una sesión. No se borra la carpeta base."""
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory, mkdtemp
import shutil

from osgeo import ogr, osr
from .exports import export_points


def _source_reference(wkt):
    sr = osr.SpatialReference()
    if not wkt or sr.ImportFromWkt(wkt) != 0:
        raise ValueError("Los puntos requieren un sistema de referencia válido.")
    if not sr.GetAuthorityCode(None):
        try:
            sr.AutoIdentifyEPSG()
        except RuntimeError:
            pass
    name,code = sr.GetAuthorityName(None),sr.GetAuthorityCode(None)
    if name and code:
        return f"{name}:{code}"
    return sr.ExportToWkt()


def _source(r, key):
    if not r.get(key):
        raise ValueError("Falta el informe solicitado." if key=="pdf" else "Falta el ráster de estratos.")
    src = Path(r[key]).resolve(strict=True)
    if not src.is_file() or not src.stat().st_size:
        raise ValueError("Uno de los productos temporales está vacío o no es un archivo.")
    source = (r.get('cfg') or r.get('config') or {}).get('input')
    if source and Path(source).exists() and src.samefile(source):
        raise ValueError("No se puede exportar el ortomosaico original como producto derivado.")
    return src


def _vectors(stage, r, fmt, split):
    module = int(r['module'])
    composite = module==2 and bool(r.get('subpoints'))
    pts = r['subpoints'] if composite else r['points']
    if not pts:
        raise ValueError("No hay sitios para exportar.")
    wkt = r['wkt']
    crs = _source_reference(wkt)
    if split:
        groups = defaultdict(list)
        for p in pts:
            groups[f"Estrato_{int(p['cluster_id']):02d}_M1"].append(p)
    else:
        stem = 'Puntos_M1' if module==1 else ('Submuestras_M2' if composite else 'Sitios_M2')
        groups = {stem:pts}
    for stem, group in sorted(groups.items()):
        fields = list(dict.fromkeys(k for p in group for k in p))
        if fmt in ('csv','json','kmz','gpx'):
            group = [dict(p,crs=crs) for p in group]
            if 'crs' not in fields:
                fields.append('crs')
        export_points(stage,group,wkt,stem,fields,fmt)
        if fmt in ('gpkg','shp'):
            check = ogr.Open(str(stage/(stem+'.'+fmt)),0)
            try:
                if (check is None or check.GetLayerCount()!=1 or
                        check.GetLayer(0).GetFeatureCount()!=len(group) or
                        check.GetLayer(0).GetSpatialRef() is None):
                    raise IOError("La validación de geometría, CRS o número de puntos falló.")
            finally:
                check = None
        exts = ('shp','dbf','shx','prj','cpg') if fmt=='shp' else (fmt,)
        for ext in exts:
            path = stage/(stem+'.'+ext)
            if not path.is_file() or path.stat().st_size==0:
                raise IOError("Falta un archivo de la exportación: "+path.name)
            yield path


def deliver(r, destination, fmt='gpkg', include_pdf=True, include_raster=False, split=False, trace=False, soil_map=False):
    """Crea un paquete nuevo y devuelve su Path.

    Las submuestras ya contienen los centros (sub_id=1). Al separar por
    estrato se omite el duplicado global. Se verifica la salida vectorial
    en un temporal privado. Cada archivo final se abre en modo exclusivo.
    En caso de error se revierten solo los archivos de esta llamada.
    """
    base = Path(destination).expanduser().resolve(strict=True)
    if not base.is_dir():
        raise NotADirectoryError(str(base))
    module = int(r['module'])
    if module not in (1,2):
        raise ValueError("Se requiere el resultado del módulo 1 o 2.")
    fmt = fmt.lower().strip().lstrip('.')
    if fmt not in ('none','csv','gpkg','shp','json','kmz','gpx','json_kmz'):
        raise ValueError("Elija GeoPackage, Shapefile, CSV, JSON, KMZ, GPX, JSON + KMZ o ningún vector.")
    if fmt=='none' and not include_pdf and not include_raster and not trace and not soil_map:
        raise ValueError("Seleccione al menos un producto final.")
    if include_raster and module!=1:
        raise ValueError("El mapa de estratos se exporta desde el módulo 1.")
    if split and module!=1:
        raise ValueError("La exportación separada por estrato corresponde al módulo 1.")
    files = []
    if soil_map:
        if module!=2 or not r.get('soil',{}).get('map'):
            raise ValueError('No hay un mapa de suelo validado para esta ejecución.')
        files.append((_source(r['soil'],'map'),'Kriging_M2.tif'))
    if include_pdf:
        files.append((_source(r,'pdf'),f'Informe_M{module}.pdf'))
    if include_raster:
        files.append((_source(r,'raster'),'Estratos_M1.tif'))
    made,created = [],None
    try:
        with TemporaryDirectory(dir=str(base),prefix='.geosamplelab_') as temporary:
            if trace:
                from .trace import write_trace
                files.extend((f,f.name) for f in write_trace(temporary,r))
            if fmt!='none':
                for current in (('json','kmz') if fmt=='json_kmz' else (fmt,)):
                    files.extend((src,src.name) for src in _vectors(Path(temporary),r,current,split))
            stamp = datetime.now().strftime('%Y%m%d_%H%M%S')
            created = Path(mkdtemp(dir=str(base),prefix=f'M{module}_{stamp}_'))
            for src, name in files:
                target = created/name
                with src.open('rb') as source, target.open('xb') as dest:
                    made.append(target)
                    shutil.copyfileobj(source,dest,1024*1024)
                if target.stat().st_size != src.stat().st_size:
                    raise IOError("Copia incompleta de "+name)
        return created
    except BaseException:
        # No utilizar rmtree sobre la carpeta de entrega. Si alguien añadió
        # otros archivos durante la operación, no se deben tocar.
        for f in made:
            try:
                f.unlink()
            except FileNotFoundError:
                pass
        if created is not None:
            try:
                created.rmdir()
            except OSError:
                pass
        raise
