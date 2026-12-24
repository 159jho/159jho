# Cartografía de humedales y clasificación de coberturas con dron

Dos herramientas de Python para reproducir los pasos cartográficos posteriores al ajuste de un clasificador. Admiten archivos locales y generan capas de visualización, recuentos y controles de coincidencia. El entrenamiento y la selección del umbral son etapas previas.

## Preparación

Entorno probado con Python 3.12, NumPy, Rasterio, SciPy, GeoPandas y Shapely 2. GDAL debe admitir GeoTIFF, PNG y WebP. Ejecute los comandos desde la carpeta del código en un entorno propio.

```powershell
python -m pip install numpy rasterio scipy geopandas "shapely>=2"
python ./delimitar_humedal.py --help
python ./coberturas_rpas.py --help
```

Utilice siempre un directorio de salida nuevo y separado de las fuentes. Mantenga los datos de investigación, mapas y metadatos espaciales en un espacio privado.

## Delimitación

Se requieren la predicción de probabilidad, tres bandas en la misma malla, el polígono suavizado y el límite de corte. Use un sistema proyectado en metros, píxeles con norte arriba y NoData explícito. Guarde el umbral exacto elegido en el ajuste como un número con punto decimal en `datos/umbral.txt`. Ejemplo con rutas genéricas para PowerShell.

```powershell
$umbral = (Get-Content -Raw ./datos/umbral.txt).Trim()
python ./delimitar_humedal.py --probabilidad ./datos/probabilidad.tif --rgb ./datos/rojo.tif ./datos/verde.tif ./datos/azul.tif --suavizado ./datos/suavizado.gpkg --limite ./datos/limite.gpkg --umbral "$umbral" --salida ./resultado_humedal
```

La superficie analítica cuenta las celdas que alcanzan el umbral y cuyo centro queda dentro del límite. La superficie cartográfica se calcula en la intersección del polígono suavizado con el límite. El script genera la máscara GeoTIFF, el polígono GeoJSON, las imágenes de visualización y un resumen JSON.

Los argumentos opcionales `--control-raster` y `--control-vector` permiten contrastar la salida con dos referencias. El argumento `--oof` admite predicciones de validación cruzada con campos `rol`, `y` y `p_oof_media`. Se distinguen los roles `presencia`, `pseudoausencia` y `ausencia_evaluacion`.

## Coberturas con dron

Los mapas de referencia deben ser GeoTIFF de una banda con códigos enteros positivos, 0 para NoData, paleta, malla común y proyección métrica. La ortofoto puede tener otra resolución. Este ejemplo usa una imagen RGB con una cuarta banda alfa. Ajuste bandas, pirámide y rango a su imagen. Omita las opciones de alfa o pirámide si faltan.

```powershell
python ./coberturas_rpas.py --clases grupos.tif detalle.tif --rgb orto.tif --alfa 4 --umbral-alfa 128 --rango 10 242 --piramide 1 --calidad 88 --probabilidades probabilidades.tif --grupos "1,2,3|4,5|6" --moda 3 --min-m2 0.5 --exigir-coincidencia --salida ./resultado_coberturas
```

La opción de reagrupación toma una banda de probabilidad por clase. Primero suma las probabilidades de cada grupo y luego selecciona el grupo de mayor probabilidad. El filtro de moda y el tamaño mínimo de parche se aplican después. La opción `--exigir-coincidencia` informa de diferencias con el primer mapa y detiene el proceso si la reconstrucción difiere. Para exportar las clases existentes y sus recuentos sin reconstruir grupos, omita los parámetros desde `--probabilidades` hasta `--exigir-coincidencia`.

La salida incluye dos PNG indexados en la malla original, un RGB de referencia para el visor, metadatos JSON y, al reagrupar, un GeoTIFF. Calcule las áreas con las celdas clasificadas. La coincidencia con un producto previo verifica la implementación. Para determinar la exactitud temática se necesitan observaciones de referencia independientes.
