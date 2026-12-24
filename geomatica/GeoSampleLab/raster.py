# SPDX-License-Identifier: GPL-3.0-or-later
"""Acceso común mediante GDAL para imágenes, máscaras, terreno y estratos."""
import numpy as np
from osgeo import gdal, osr


def _array(band, win):
    data = band.ReadAsArray(*win)
    if data is None:
        raise OSError("GDAL no pudo leer una ventana del ráster.")
    return data


class Raster:
    def __init__(self, path):
        self.path = str(path)
        d = self.ds = gdal.Open(self.path, gdal.GA_ReadOnly)
        if d is None:
            raise ValueError("No se pudo abrir el ráster.")
        self.width, self.height, self.count = d.RasterXSize, d.RasterYSize, d.RasterCount
        self.gt = d.GetGeoTransform(can_return_null=True)
        self.wkt = d.GetProjection()
        if not self.gt or not self.wkt:
            raise ValueError("El archivo requiere georreferenciación y SRC.")
        self.crs = osr.SpatialReference()
        self.crs.ImportFromWkt(self.wkt)
        self.projected = bool(self.crs.IsProjected())
        self.unit_factor = float(self.crs.GetLinearUnits()) if self.projected else None
        self.rx = float(np.hypot(self.gt[1], self.gt[4]))
        self.ry = float(np.hypot(self.gt[2], self.gt[5]))
        self.pixel_area = (abs(self.gt[1]*self.gt[5] - self.gt[2]*self.gt[4])
                           * self.unit_factor**2 if self.projected else None)
        self.bands, self.alpha = [], []
        for i in range(1, self.count+1):
            b = d.GetRasterBand(i)
            color = b.GetColorInterpretation()
            if color == gdal.GCI_AlphaBand:
                self.alpha.append(i)
            self.bands.append(dict(
                index=i, description=b.GetDescription() or '',
                color=gdal.GetColorInterpretationName(color), dtype=gdal.GetDataTypeName(b.DataType),
                nodata=b.GetNoDataValue(), scale=b.GetScale() if b.GetScale() is not None else 1.,
                offset=b.GetOffset() if b.GetOffset() is not None else 0., block=list(b.GetBlockSize())))

    def validate(self, indices):
        if not self.projected or abs(self.unit_factor-1) > 1e-7:
            raise ValueError("Reproyecte los datos a un SRC proyectado en metros.")
        g = self.gt
        if g[1] <= 0 or g[5] >= 0 or g[2] or g[4]:
            raise ValueError("Utilice una cuadrícula con el norte arriba y sin rotación.")
        if (not len(indices) or len(set(indices)) != len(indices) or
                any(i < 1 or i > self.count or i in self.alpha for i in indices)):
            raise ValueError("Seleccione bandas válidas sin repeticiones y excluya la banda alfa.")

    def close(self):
        self.ds = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def raw(self, index, win):
        """Banda sin escalar y validez propia. Las máscaras explícitas no anulan NoData."""
        band = self.ds.GetRasterBand(index)
        a = _array(band, win)
        valid = np.isfinite(a)
        nodata = band.GetNoDataValue()
        if nodata is not None:
            valid &= a != nodata
        if not band.GetMaskFlags() & gdal.GMF_ALL_VALID:
            valid &= _array(band.GetMaskBand(), win) > 0
        return a, valid

    def _read(self, indices, win, values):
        valid = np.ones((win[3], win[2]), bool)
        data = np.empty((*valid.shape, len(indices)), np.float32) if values else None
        for j, i in enumerate(indices):
            a, mask = self.raw(i, win)
            valid &= mask
            meta = self.bands[i-1]
            if values or meta["scale"] != 1. or meta["offset"] or a.dtype.itemsize > 4:
                # Evita que el centinela Float32 mínimo desborde al aplicar una escala.
                with np.errstate(invalid="ignore", over="ignore"):
                    scaled = a.astype(np.float32, copy=False)
                    if meta["scale"] != 1. or meta["offset"]:
                        scaled = (scaled * meta["scale"] + meta["offset"]).astype(np.float32, copy=False)
                valid &= np.isfinite(scaled)
                if values:
                    data[..., j] = scaled
        for i in self.alpha:
            a, mask = self.raw(i, win)
            valid &= mask & (a > 0)
        if values:
            data[~valid] = 0
        return data, valid

    def valid(self, indices, win):
        return self._read(indices, win, False)[1]

    def read(self, indices, win):
        return self._read(indices, win, True)

    def xy(self, row, col):
        g = self.gt
        return (g[0]+(col+.5)*g[1]+(row+.5)*g[2], g[3]+(col+.5)*g[4]+(row+.5)*g[5])

    def info(self):
        return dict(width=self.width, height=self.height, count=self.count, bands=self.bands,
                    resolution_x=self.rx, resolution_y=self.ry, projected=self.projected,
                    pixel_area_m2=self.pixel_area, wkt=self.wkt)


class LabelWriter:
    def __init__(self, path, raster):
        self.path = str(path)
        self.ds = gdal.GetDriverByName('GTiff').Create(
            self.path, raster.width, raster.height, 1, gdal.GDT_UInt16,
            options=['TILED=YES', 'BLOCKXSIZE=256', 'BLOCKYSIZE=256', 'COMPRESS=DEFLATE',
                     'BIGTIFF=IF_SAFER'])
        if self.ds is None:
            raise IOError('No se pudo crear GeoTIFF.')
        self.ds.SetGeoTransform(raster.gt)
        self.ds.SetProjection(raster.wkt)
        self.ds.GetRasterBand(1).SetNoDataValue(0)

    def write(self, w, a):
        if self.ds.GetRasterBand(1).WriteArray(a, w[0], w[1]) != 0:
            raise IOError('Error de escritura.')

    def close(self):
        self.ds.FlushCache()
        self.ds = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def windows(width, height, size):
    for y in range(0, height, size):
        for x in range(0, width, size):
            yield x, y, min(size, width-x), min(size, height-y)
