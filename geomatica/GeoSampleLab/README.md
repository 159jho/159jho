# GeoSampleLab

**Jhonsy O. Silva-López**  
Complemento experimental de QGIS para estratificación de ortomosaicos y planificación de campañas de muestreo ambiental. La versión instalada se identifica en metadata.txt y en el panel. Consulte Ayuda para las referencias científicas, la descripción de campos y los controles del modelo.

**Distribución del 23 de diciembre de 2026.** Esta edición de GeoSampleLab 0.3.0 omite los datos de demostración y sus controles. Se adaptaron la ayuda y los metadatos para la distribución pública. Los algoritmos de análisis y muestreo se conservan.

## Instalación local

1. Si trabaja con una versión anterior, exporte sus etiquetas y mapas pendientes antes de actualizar. Conserve su ZIP por si desea regresar.
2. En QGIS, abra **Complementos → Administrar e instalar complementos → Instalar desde ZIP**. Seleccione el ZIP del complemento. Active GeoSampleLab y reinicie QGIS si reemplazó una versión ya cargada.
3. Esta distribución requiere QGIS 3.40 o posterior con GDAL/OGR, NumPy y Matplotlib disponibles en el intérprete de QGIS. La compatibilidad con QGIS 4 y Qt 6 sigue en evaluación.
4. Pulse **Abrir ráster** o **Capa activa** para trabajar con su propio ortomosaico. El paquete se distribuye sin datos.

## Flujo recomendado

- Abra el ráster local proyectado en metros, con el norte arriba y sin rotación. Verifique bandas, escala, desplazamiento y calibración. Identifique la banda de borde rojo y NIR según el archivo. Descarte alfa, bandas auxiliares y térmica cuando no correspondan al objetivo.
- En **Área** configure un polígono y, si hace falta, exclusiones o NoData manual. El filtro automático exige al menos tres bandas sin máscara ni NoData y cero simultáneo. Puede desactivarse. Los valores manuales también se comparan simultáneamente antes del escalado.
- En **M1** revise K, las cuotas y los grupos menores al 1 %. El valor inicial de cuatro grupos es editable. El DEM opcional se alinea por interpolación bilineal. El suavizado de 3 × 3 precede a los índices. El tamaño de bloque regula la memoria. Cambió el mecanismo de selección respecto de 0.2.1, por lo que repetir la semilla de esa versión puede dar coordenadas distintas.
- Verifique los puntos candidatos antes de entrenar un clasificador. Cada etiqueta guardada se copia en la subcarpeta GeoSampleLab/etiquetas del perfil local de QGIS. Reabra las sesiones .gsl.json, el GeoPackage o el Shapefile M1. El panel conserva las cabeceras si se solicita. Estos archivos pueden contener datos personales y coordenadas. Proteja su perfil y retire las copias que ya no necesite.
- En **M2** seleccione el método, el total de sitios y las tomas por sitio. Con un mapa de estratos, la comparación de diseños usa una huella común. Las mallas recortadas pueden dar un total distinto. Para volver a usar el mapa otro día, guarde el GeoTIFF M1.
- Para explorar una propiedad del suelo, cargue un CSV UTF-8 con id, x, y y una columna medida. Indique el nombre y la unidad. Se analizan sitios distintos en el mismo SRC del ráster. Un CSV inválido genera una advertencia y conserva el diseño. Una muestra compuesta constituye una sola unidad analítica.
- El kriging ordinario solo se ofrece para ajustes estables que mejoran la referencia en la comparación espacial interna. Se limita a la envolvente de las mediciones, la máscara y el alcance. La celda de predicción es de visualización. Para datos escasos se muestran las observaciones sin forzar un modelo. Con 12 sitios no se produce un mapa de kriging.
- Al exportar, elija las salidas que necesite. Para repetir el cálculo, active JSON de parámetros y CSV de estratos y conserve los archivos fuente. Los campos f01 y siguientes se identifican en el JSON y mediante alias al añadir las capas exportadas desde el panel. GPX y KMZ usan WGS 84. Para conservar todos los atributos se recomienda GeoPackage.

## Procesos

Busque GeoSampleLab en la caja de herramientas. En el modelador conecte STRATA de M1 con STRATA de M2 y use el mismo ráster INPUT. Para ejecutar los módulos desde la consola Python de QGIS, defina las variables `imagen` y `carpeta` con las rutas de entrada y salida.

```python
import processing
m1 = processing.run('geosamplelab:estratos', {
    'INPUT': imagen, 'K': 4, 'POINTS': 96, 'SEED': 42, 'OUTPUT': carpeta})
m2 = processing.run('geosamplelab:suelos', {
    'INPUT': imagen, 'STRATA': m1['STRATA'], 'METHOD': 1,
    'COMPARE': True, 'POINTS': 120, 'PER_SITE': 5, 'RADIUS': 3,
    'SEED': 42, 'OUTPUT': carpeta})
```

Los algoritmos generan productos en carpetas nuevas. El panel permite una selección más detallada de salidas. El modelo del suelo es isotrópico y usa una comparación por cuadrantes, sin validación externa. Para tesis y publicaciones documente la revisión de la máscara, la justificación de K, las restricciones de campo y la independencia del conjunto de evaluación.

## Licencia

GPL-3.0-or-later. Consulte LICENSE. La fuente IBM Plex Sans usa la licencia SIL OFL 1.1 incluida en font/OFL.txt. El software se entrega sin garantía. El complemento procesa los datos localmente. Los enlaces de la ayuda se abren solo al seleccionarlos.
