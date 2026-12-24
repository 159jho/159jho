# SPDX-License-Identifier: GPL-3.0-or-later
"""Marco de muestreo común. Solo se materializa una máscara Byte por bloques.

El VRT conserva las bandas de la imagen original. El DEM opcional se consulta
mediante otro VRT, sin remuestrear el mosaico ni modificar archivos fuente.
Los archivos temporales pertenecen a la carpeta privada de la ejecución.
"""
from contextlib import ExitStack
from pathlib import Path
from tempfile import mkdtemp
from xml.etree import ElementTree as ET

import numpy as np
from osgeo import gdal, ogr, osr

from .raster import Raster, windows


def _burn(dataset, uri, value, notify):
    """Rasteriza los centros incluidos en la unión de polígonos y respeta huecos."""
    path, _, name = str(uri).partition('|layername=')
    data = ogr.Open(path, 0)
    if data is None:
        raise ValueError(f'No se pudo abrir la máscara vectorial {Path(path).name}.')
    if not name and data.GetLayerCount() != 1:
        raise ValueError('Indique una capa de polígonos con archivo.gpkg|layername=nombre.')
    layer = data.GetLayerByName(name) if name else data.GetLayer(0)
    if layer is None or not layer.GetSpatialRef():
        raise ValueError(f'La máscara {Path(path).name} requiere una capa con SRC definido.')
    src = layer.GetSpatialRef().Clone()
    dst = dataset.GetSpatialRef().Clone()
    for sr in (src, dst):
        sr.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    transform = None if src.IsSame(dst) else osr.CoordinateTransformation(src, dst)
    if not src.IsSame(dst) and transform is None:
        raise ValueError('No se pudo transformar la máscara al SRC de la imagen.')
    mem = ogr.GetDriverByName('Memory').CreateDataSource('')
    target = mem.CreateLayer('zonas', dst, ogr.wkbUnknown)
    count = 0
    for item in layer:
        geom = item.GetGeometryRef()
        if geom is None or geom.IsEmpty() or ogr.GT_Flatten(geom.GetGeometryType()) not in (
                ogr.wkbPolygon, ogr.wkbMultiPolygon):
            raise ValueError(f'{Path(path).name} debe contener solo polígonos no vacíos.')
        poly = geom.Clone()
        poly.FlattenTo2D()
        if transform is not None and poly.Transform(transform) != ogr.OGRERR_NONE:
            raise ValueError(f'No se pudo reproyectar el polígono {item.GetFID()}.')
        if not poly.IsValid() or not np.isfinite(poly.GetEnvelope()).all():
            raise ValueError(f'Repare el polígono {item.GetFID()} en {Path(path).name}.')
        feature = ogr.Feature(target.GetLayerDefn())
        feature.SetGeometry(poly)
        if target.CreateFeature(feature) != ogr.OGRERR_NONE:
            raise OSError('No se pudo preparar la máscara de polígonos.')
        count += 1
        if count % 256 == 0:
            notify(None, None)
    if not count:
        raise ValueError(f'La máscara {Path(path).name} está vacía.')
    target.ResetReading()
    if gdal.RasterizeLayer(dataset, [1], target, burn_values=[value],
                           options=['ALL_TOUCHED=FALSE']) != gdal.CE_None:
        raise OSError('No se pudo rasterizar la máscara de polígonos.')
    return dict(layer=layer.GetName(), features=count, transformed=transform is not None,
                rule='pixel_center', source_crs=src.ExportToWkt())


def _align_dem(src, grid, file):
    if src.count != 1 or src.alpha:
        raise ValueError('El DEM debe ser una sola banda continua y georreferenciada.')
    x, dx, _, y, _, dy = grid.gt
    ds = gdal.Warp(str(file), src.ds, format='VRT', width=grid.width, height=grid.height,
                   dstSRS=grid.wkt, outputBounds=(x, y+grid.height*dy, x+grid.width*dx, y),
                   outputType=gdal.GDT_Float32, resampleAlg='bilinear', dstNodata='nan',
                   errorThreshold=0.0, overviewLevel='NONE', warpMemoryLimit=64)
    if ds is None:
        raise ValueError('No se pudo alinear el DEM con el ortomosaico.')
    ds.FlushCache()
    ds = None


def _view(grid, mask_path, dem, filename):
    # Crear el VRT con GDAL permite conservar escalas, offsets, colores y SRC.
    vrt = gdal.Translate(str(filename), grid.ds, format='VRT', maskBand='none')
    if vrt is None:
        raise OSError('No se pudo crear la vista del ortomosaico.')
    vrt.FlushCache()
    vrt = None
    tree = ET.parse(str(filename))
    root = tree.getroot()
    for parent in [root] + root.findall('VRTRasterBand'):
        for child in parent.findall('MaskBand'):
            parent.remove(child)

    def link(band, name):
        source = ET.SubElement(band, 'SimpleSource')
        ET.SubElement(source, 'SourceFilename', relativeToVRT='1').text = name
        ET.SubElement(source, 'SourceBand').text = '1'

    if dem is not None:
        band = ET.SubElement(root, 'VRTRasterBand', dataType='Float32', band=str(grid.count+1))
        ET.SubElement(band, 'Description').text = 'DEM'
        ET.SubElement(band, 'NoDataValue').text = 'nan'
        ET.SubElement(band, 'Scale').text = str(dem.bands[0]['scale'])
        ET.SubElement(band, 'Offset').text = str(dem.bands[0]['offset'])
        link(band, 'dem.vrt')
    mask = ET.SubElement(ET.SubElement(root, 'MaskBand'), 'VRTRasterBand', dataType='Byte')
    link(mask, mask_path.name)
    tree.write(str(filename), encoding='utf-8')


def _check_grid(other, grid):
    if (other.count != 1 or other.width != grid.width or other.height != grid.height
            or not np.allclose(other.gt, grid.gt, rtol=0., atol=min(grid.rx,grid.ry)*1e-6)
            or not grid.crs.IsSame(other.crs)):
        raise ValueError('Se requiere un mapa de estratos de una banda en la misma rejilla y SRC.')


def _combine(grid, bands, nodata, area, dem, strata, info, path, block, notify):
    """Cuenta las exclusiones sucesivas sin duplicar píxeles entre categorías."""
    mask = gdal.GetDriverByName('GTiff').Create(
        str(path), grid.width, grid.height, 1, gdal.GDT_Byte,
        options=['TILED=YES', 'COMPRESS=DEFLATE', 'BIGTIFF=IF_SAFER', 'SPARSE_OK=YES'])
    if mask is None:
        raise OSError('No se pudo crear la máscara temporal.')
    mask.SetGeoTransform(grid.gt)
    mask.SetProjection(grid.wkt)
    layer = mask.GetRasterBand(1)
    for key, value in (('aoi', 1), ('exclude', 2)):
        if area.get(key):
            notify(2 if key == 'aoi' else 4, 'Rasterizando polígonos por centro de píxel')
            info[key] = _burn(mask, area[key], value, notify)
    total = grid.width*grid.height
    tally = dict(native=0, background=0, exclusion=0, outside_aoi=0, dem=0, strata=0)
    included = seen = 0
    for win in windows(grid.width, grid.height, block):
        x, y, nx, ny = win
        valid = np.ones((ny, nx), bool)
        match = np.ones_like(valid) if nodata is not None else None
        for i in bands:
            values, ok = grid.raw(i, win)
            valid &= ok
            if match is not None:
                match &= values == nodata
        for i in grid.alpha:
            values, ok = grid.raw(i, win)
            valid &= ok & (values > 0)
        tally['native'] += int(valid.size - valid.sum())

        def drop(key, condition):
            tally[key] += int(np.count_nonzero(valid & condition))
            valid[condition] = False

        if match is not None:
            drop('background', match)
        if area.get('aoi') or area.get('exclude'):
            zones = layer.ReadAsArray(*win)
            if zones is None:
                raise OSError('No se pudo leer la máscara de polígonos.')
            if area.get('exclude'):
                drop('exclusion', zones == 2)
            if area.get('aoi'):
                drop('outside_aoi', zones != 1)
        if dem is not None:
            drop('dem', ~dem.raw(1, win)[1])
        if strata is not None:
            codes, ok = strata.raw(1, win)
            drop('strata', (~ok) | (codes <= 0))
            p = codes[valid]
            if np.any(p > 2147483647) or np.any(p != np.floor(p)):
                raise ValueError('Los códigos de estrato deben ser enteros positivos de 32 bits.')
        if layer.WriteArray(valid.astype('uint8')*255, x, y) != gdal.CE_None:
            raise OSError('No se pudo escribir la máscara temporal.')
        seen += valid.size
        included += int(valid.sum())
        notify(5+94*seen/total, 'Delimitando el área elegible')
    mask.FlushCache()
    layer = mask = None
    if not included:
        raise ValueError('La intersección de las máscaras no contiene píxeles válidos. Revise el SRC y las exclusiones.')
    info.update(excluded_pixels=tally, valid_pixels=included, excluded_pct=100*(total-included)/total,
                valid_area_ha=included*grid.pixel_area/10000)
    if info['auto_zero_applied'] and tally['background']:
        info['warnings'].append(
            f'Fondo automático excluido en {tally["background"]:,} celdas '
            f'({100*tally["background"]/total:.2f} %) con cero en todas las bandas activas. '
            'Desactive esta regla si son datos válidos.')


def prepare(cfg, folder, notify=lambda p,m: None):
    """Aplica soporte espacial antes de entrenar M1 o distribuir sitios de M2.

    M2 usa la misma huella del mapa de estratos para comparar los cuatro métodos.
    El recuento se refiere al marco, antes de validar índices espectrales de M1.
    """
    out = dict(cfg)
    bands, roles = list(cfg['bands']), list(cfg.get('roles', []))
    out.update(source_input=str(cfg['input']), source_bands=list(bands), source_roles=list(roles),
               input=str(cfg['input']), bands=bands)
    if 'roles' in cfg:
        out['roles'] = roles
    nodata = cfg.get('manual_nodata')
    if nodata is not None:
        nodata = float(nodata)
        if not np.isfinite(nodata):
            raise ValueError('Indique un NoData manual numérico y finito.')
        out['manual_nodata'] = nodata
    block = min(1024, int(cfg.get('block', 512)))
    if block <= 0:
        raise ValueError('El tamaño de bloque debe ser positivo.')
    with ExitStack() as stack:
        grid = stack.enter_context(Raster(cfg['input']))
        grid.validate(bands)
        native = bool(grid.alpha) or any(
            grid.bands[i-1]['nodata'] is not None or
            not (grid.ds.GetRasterBand(i).GetMaskFlags() & gdal.GMF_ALL_VALID) for i in bands)
        auto = bool(nodata is None and cfg.get('auto_zero', True) and not native and len(bands)>=3)
        if auto:
            nodata = 0.
        dem_path = cfg.get('dem') if cfg['module']==1 else None
        st_path = cfg.get('strata_path') if cfg['module']==2 else None
        info = dict(total_pixels=grid.width*grid.height, native_mask=native,
                    auto_zero_applied=auto, raw_nodata_all_bands=nodata,
                    strata_support=bool(st_path), warnings=[], geotransform=list(grid.gt))
        out['preparation'] = info
        if not native and nodata is None:
            info['warnings'].append('Imagen sin NoData, alfa ni máscara interna. Revise el fondo antes de usar los sitios.')
        if not (nodata is not None or cfg.get('aoi') or cfg.get('exclude') or dem_path or st_path):
            return out
        temp = Path(mkdtemp(prefix='marco-', dir=str(folder)))
        original_dem = aligned = strata = None
        if st_path:
            strata = stack.enter_context(Raster(st_path))
            _check_grid(strata, grid)
        if dem_path:
            notify(1, 'Alineando la elevación con remuestreo bilineal')
            original_dem = stack.enter_context(Raster(dem_path))
            _align_dem(original_dem, grid, temp/'dem.vrt')
            aligned = stack.enter_context(Raster(temp/'dem.vrt'))
            _check_grid(aligned, grid)
            info['dem'] = dict(resampling='bilinear', original_resolution=[original_dem.rx,original_dem.ry],
                               original_crs=original_dem.wkt, target_resolution=[grid.rx,grid.ry],
                               scale=original_dem.bands[0]['scale'], offset=original_dem.bands[0]['offset'])
        _combine(grid, bands, nodata, cfg, aligned, strata, info, temp/'mask.tif', block, notify)
        _view(grid, temp/'mask.tif', original_dem, temp/'area.vrt')
        if aligned is not None:
            bands.append(grid.count+1)
            roles.append('DEM')
        out['input'] = str(temp/'area.vrt')
    notify(100, 'Marco de muestreo preparado')
    return out
