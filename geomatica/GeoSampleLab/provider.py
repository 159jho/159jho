# SPDX-License-Identifier: GPL-3.0-or-later
"""Algoritmos de GeoSampleLab para la caja de herramientas y el modelador."""
from pathlib import Path
from tempfile import TemporaryDirectory

from qgis.PyQt.QtGui import QIcon
from qgis.core import (
    Qgis, QgsProcessingAlgorithm, QgsProcessingException, QgsProcessingProvider,
    QgsProcessingOutputFile, QgsProcessingOutputNumber, QgsProcessingOutputRasterLayer,
    QgsProcessingOutputVectorLayer, QgsProcessingParameterBand, QgsProcessingParameterBoolean,
    QgsProcessingParameterEnum, QgsProcessingParameterFeatureSource,
    QgsProcessingParameterFile, QgsProcessingParameterFolderDestination,
    QgsProcessingParameterNumber, QgsProcessingParameterRasterLayer, QgsProcessingParameterString,
)

from .common import METHOD, ROLE

_ALLOC = ('hybrid', 'proportional', 'equal')
_TYPES = Qgis.ProcessingNumberParameterType
_POINT = Qgis.ProcessingSourceType.VectorPoint
_POLYGON = Qgis.ProcessingSourceType.VectorPolygon


class Provider(QgsProcessingProvider):
    def id(self):
        return 'geosamplelab'

    def name(self):
        return 'GeoSampleLab'

    def icon(self):
        return QIcon(str(Path(__file__).with_name('icon.png')))

    def loadAlgorithms(self):
        for module in (1, 2):
            self.addAlgorithm(_Analysis(module))


class _Analysis(QgsProcessingAlgorithm):
    def __init__(self, module):
        super().__init__()
        self.module = module

    def createInstance(self):
        return _Analysis(self.module)

    def name(self):
        return 'estratos' if self.module == 1 else 'suelos'

    def displayName(self):
        return ('M1 · Estratos espectrales y puntos candidatos' if self.module == 1
                else 'M2 · Diseño del muestreo de suelos')

    def shortHelpString(self):
        detail = (
            'Use K de 2 a 64 o 0 para explorar por silueta. Para calcular índices, indique '
            'un rol por banda en el orden seleccionado. Por ejemplo, para cinco bandas '
            'azul, verde, rojo, borde rojo e infrarrojo cercano use Blue,Green,Red,Red Edge,NIR. '
            'Puede conectar la salida STRATA con la entrada homónima de M2.'
            if self.module == 1 else
            'Los diseños estratificados requieren STRATA en la misma rejilla. Si se proporciona, '
            'todos los diseños quedan restringidos a su superficie válida. En los diseños de malla '
            'la densidad determina la separación. En muestras compuestas la primera toma '
            'identifica el centro. El CSV opcional requiere id, x, y y una columna de medición, '
            'con coordenadas expresadas en el SRC de la imagen.'
        )
        return ('Seleccione un ráster local en un SRC proyectado en metros, con norte arriba. '
                'Si omite las bandas se utilizarán todas salvo alfa. El NoData manual se compara '
                'con los valores originales y exige coincidencia simultánea en todas las bandas '
                'seleccionadas. Desactive el fondo automático si los ceros son válidos. '
                + detail + ' Cada ejecución genera una subcarpeta nueva con los productos, '
                'el informe y los parámetros. Seleccione una carpeta permanente para conservarlos.')

    def initAlgorithm(self, config=None):
        add = self.addParameter

        def advanced(parameter):
            parameter.setFlags(parameter.flags() | Qgis.ProcessingParameterFlag.Advanced)
            add(parameter)

        def number(key, name, value, low, high, decimal=False, extra=False):
            param = QgsProcessingParameterNumber(
                key, name, _TYPES.Double if decimal else _TYPES.Integer, value,
                optional=value is None, minValue=low, maxValue=high)
            (advanced if extra else add)(param)

        add(QgsProcessingParameterRasterLayer('INPUT', 'Ortomosaico local'))
        add(QgsProcessingParameterBand('BANDS', 'Bandas activas', parentLayerParameterName='INPUT',
                                        optional=True, allowMultiple=True))
        for key, title in (('AOI', 'Área de estudio'), ('EXCLUDE', 'Polígonos de exclusión')):
            add(QgsProcessingParameterFeatureSource(key, title, [_POLYGON], optional=True))
        add(QgsProcessingParameterNumber('NODATA', 'NoData manual en todas las bandas activas',
                                         _TYPES.Double, optional=True))
        add(QgsProcessingParameterBoolean('AUTO_ZERO', 'Excluir cero simultáneo en 3 o más bandas sin máscara', True))
        if self.module == 1:
            number('K', 'Estratos (0 para explorar por silueta)', 4, 0, 64)
            number('KMAX', 'K máximo para silueta', 8, 2, 64, extra=True)
            add(QgsProcessingParameterRasterLayer('DEM', 'DEM continuo para alinear', optional=True))
            add(QgsProcessingParameterString('ROLES', 'Roles de las bandas separados por comas', optional=True))
            add(QgsProcessingParameterString('INDICES', 'Índices separados por comas', optional=True))
            advanced(QgsProcessingParameterBoolean('SMOOTH', 'Suavizado de 3 × 3 píxeles', False))
            number('TRAIN', 'Píxeles de ajuste y prueba', 25000, 100, 250000, extra=True)
        else:
            add(QgsProcessingParameterRasterLayer('STRATA', 'Mapa de estratos de M1 o externo', optional=True))
            add(QgsProcessingParameterEnum('METHOD', 'Método', list(METHOD.values()), defaultValue=0))
            add(QgsProcessingParameterBoolean('COMPARE', 'Comparar diseños disponibles', False))
            number('PER_SITE', 'Tomas por sitio, incluido el centro', 1, 1, 50)
            number('RADIUS', 'Radio para submuestras (m)', 3, 0, 100000, True)
            number('DEPTH_FROM', 'Profundidad inicial (cm)', 0, 0, 100000, True, True)
            number('DEPTH_TO', 'Profundidad final (cm)', None, 0, 100000, True, True)
            advanced(QgsProcessingParameterFile('CSV', 'Mediciones de suelo', extension='csv', optional=True))
            advanced(QgsProcessingParameterString('VARIABLE', 'Columna medida', defaultValue='ph', optional=True))
            advanced(QgsProcessingParameterString('UNIT', 'Unidad de medida', optional=True))
            advanced(QgsProcessingParameterBoolean('KRIGING', 'Mapa de kriging si el ajuste lo permite', False))
        number('POINTS', 'Número de sitios', 96, 1, 100000)
        add(QgsProcessingParameterEnum('ALLOCATION', 'Asignación entre estratos',
                                        ['Híbrida', 'Proporcional al área', 'Equitativa'], defaultValue=0))
        number('DISTANCE', 'Separación mínima aleatoria (m)', 0, 0, 100000, True)
        number('SEED', 'Semilla', 42, 0, 2147480000, extra=True)
        number('BLOCK', 'Bloque (px)', 512, 32, 2048, extra=True)
        add(QgsProcessingParameterFolderDestination('OUTPUT', 'Carpeta de resultados'))
        self.addOutput(QgsProcessingOutputVectorLayer('VECTOR', 'Puntos o submuestras', _POINT))
        self.addOutput(QgsProcessingOutputNumber('COUNT', 'Sitios generados'))
        self.addOutput(QgsProcessingOutputFile('REPORT', 'Informe PDF'))
        self.addOutput(QgsProcessingOutputFile('PARAMS', 'Parámetros JSON'))
        self.addOutput(QgsProcessingOutputFile('TABLE', 'Tabla de estratos CSV'))
        if self.module == 1:
            self.addOutput(QgsProcessingOutputRasterLayer('STRATA', 'Mapa de estratos'))
        else:
            self.addOutput(QgsProcessingOutputRasterLayer('SOIL_MAP', 'Kriging si procede'))

    def _options(self, params, ctx, feedback):
        from .raster import Raster

        def text(key):
            return self.parameterAsString(params, key, ctx).strip()

        def integer(key):
            return self.parameterAsInt(params, key, ctx)

        def real(key):
            return self.parameterAsDouble(params, key, ctx)

        def flag(key):
            return self.parameterAsBool(params, key, ctx)

        def local(key):
            # Las rutas de archivo no precisan instanciar otra capa ni calcular
            # histogramas de visualización al abrir el ráster con QGIS.
            value = params.get(key)
            if isinstance(value, str) and Path(value).is_file():
                return str(Path(value).resolve())
            layer = self.parameterAsRasterLayer(params, key, ctx)
            if layer is None:
                if key == 'INPUT' or text(key):
                    raise ValueError(f'No se pudo abrir el ráster {key}.')
                return None
            path = Path(layer.source().split('|', 1)[0])
            if not path.is_file():
                raise ValueError(f'{key} requiere un archivo ráster local.')
            return str(path.resolve())

        path = local('INPUT')
        bands = self.parameterAsInts(params, 'BANDS', ctx)
        # Algunas tablas por lotes escriben las bandas como texto.
        entered = params.get('BANDS')
        if isinstance(entered, str):
            try:
                bands = [int(x) for x in entered.replace(';', ',').split(',') if x.strip()]
            except ValueError as exc:
                raise ValueError('Use números de banda separados por comas.') from exc
        with Raster(path) as raster:
            if not bands:
                bands = [i for i in range(1,raster.count+1) if i not in raster.alpha]
            raster.validate(bands)
        cfg = dict(module=self.module, input=path, bands=bands, roles=['Other']*len(bands),
                   block=integer('BLOCK'), seed=integer('SEED'), points=integer('POINTS'),
                   allocation=_ALLOC[self.parameterAsEnum(params, 'ALLOCATION', ctx)],
                   min_distance=real('DISTANCE'), auto_zero=flag('AUTO_ZERO'),
                   manual_nodata=real('NODATA') if text('NODATA') else None)
        for key in ('AOI','EXCLUDE'):
            if text(key) or self.parameterAsSource(params,key,ctx) is not None:
                filename, layer = self.parameterAsCompatibleSourceLayerPathAndLayerName(
                    params, key, ctx, ['gpkg','shp','geojson'], 'gpkg', feedback)
                if not filename:
                    raise ValueError(f'No se pudo preparar la capa {key}.')
                cfg[key.lower()] = filename + ('|layername='+layer if layer else '')
        if self.module == 1:
            if text('ROLES'):
                lookup = {v.casefold():k for k,t in ROLE.items() if k != 'Exclude' for v in (k,t)}
                roles = [lookup.get(x.strip().casefold()) for x in text('ROLES').split(',')]
                if not all(roles) or len(roles) != len(bands):
                    raise ValueError('Indique un rol válido por banda activa o deje el campo vacío.')
                cfg['roles'] = roles
            indices = [v.strip() for v in text('INDICES').split(',') if v.strip()]
            cfg.update(k=integer('K'), kmax=integer('KMAX'), train_pixels=integer('TRAIN'),
                       smooth=flag('SMOOTH'), value_kind='digital', dem=local('DEM'),
                       indices=['ExG' if v.lower()=='exg' else v.upper() for v in indices])
        else:
            cfg.update(method=tuple(METHOD)[self.parameterAsEnum(params, 'METHOD', ctx)],
                       compare=flag('COMPARE'), strata_path=local('STRATA'),
                       per_site=integer('PER_SITE'), radius=real('RADIUS'),
                       depth_from=real('DEPTH_FROM'), depth_to=real('DEPTH_TO') if text('DEPTH_TO') else None,
                       soil_file=self.parameterAsFile(params,'CSV',ctx) or None,
                       soil_variable=text('VARIABLE'), soil_unit=text('UNIT'), soil_map=flag('KRIGING'))
        return cfg

    def processAlgorithm(self, parameters, context, feedback):
        from .analysis import execute
        from .delivery import deliver

        last = None

        def progress(percent, status):
            nonlocal last
            if feedback.isCanceled():
                raise InterruptedError('Ejecución cancelada.')
            if percent is not None:
                feedback.setProgress(0.96*percent)
            if status and status != last:
                feedback.setProgressText(status)
                last = status

        try:
            progress(0, 'Preparando capas')
            cfg = self._options(parameters, context, feedback)
            target = self.parameterAsFileOutput(parameters, 'OUTPUT', context)
            if not target:
                raise ValueError('Seleccione una carpeta de resultados.')
            with TemporaryDirectory(prefix='geosamplelab_') as temp:
                result = execute(cfg,temp,progress)
                for warning in result['warnings']:
                    feedback.pushWarning(str(warning))
                soil_map = bool(result.get('soil',{}).get('map'))
                progress(100, 'Guardando productos')
                Path(target).mkdir(parents=True,exist_ok=True)
                folder = deliver(result,target,include_raster=self.module==1,trace=True,soil_map=soil_map)
                vector = 'Puntos_M1' if self.module==1 else (
                    'Submuestras_M2' if result.get('subpoints') else 'Sitios_M2')
                outputs = dict(OUTPUT=str(folder), COUNT=len(result['points']),
                               VECTOR=str(folder/(vector+'.gpkg')),
                               REPORT=str(folder/f'Informe_M{self.module}.pdf'),
                               PARAMS=str(folder/f'Parametros_M{self.module}.json'),
                               TABLE=str(folder/f'Estratos_M{self.module}.csv'))
                if self.module == 1:
                    outputs['STRATA'] = str(folder/'Estratos_M1.tif')
                elif soil_map:
                    outputs['SOIL_MAP'] = str(folder/'Kriging_M2.tif')
                feedback.setProgress(100.)
                return outputs
        except InterruptedError:
            return {}
        except QgsProcessingException:
            raise
        except Exception as exc:
            raise QgsProcessingException(str(exc)) from exc
