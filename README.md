# Jhonsy O. Silva-López

Desarrollo herramientas de geomática para conectar el análisis de imágenes con el trabajo de campo.

## GeoSampleLab

<img src="https://raw.githubusercontent.com/159jho/159jho/main/geomatica/GeoSampleLab/icon.png" alt="" width="90" align="right">

**Complemento experimental para QGIS · Versión 0.3.0**

¿Dónde tomar muestras para representar la variación que se observa en un ortomosaico? Desarrollé GeoSampleLab para explorar esa pregunta antes de salir al campo. El complemento procesa las imágenes en el equipo del usuario.

[Descargar el instalador ZIP](https://github.com/159jho/159jho/raw/refs/heads/main/geomatica/instaladores/GeoSampleLab_0.3.0_QGIS.zip) · [Código fuente y guía](https://github.com/159jho/159jho/tree/main/geomatica/GeoSampleLab)

### Del ortomosaico al muestreo

| Módulo | Qué permite hacer | Productos |
| --- | --- | --- |
| M1 · Estratificación espectral | Seleccionar bandas, delimitar el área de interés y agrupar píxeles con características espectrales similares. | Mapa de estratos, puntos candidatos e informe PDF. |
| M2 · Muestreo de suelos | Comparar diseños aleatorios, sistemáticos y estratificados. Definir el número de sitios y las tomas por sitio. | Puntos de muestreo, tablas e informe PDF. |

Los estratos espectrales orientan la selección de sitios. Para analizar una propiedad del suelo se necesitan mediciones georreferenciadas.

### Instalación en QGIS

1. Descarga el [ZIP de GeoSampleLab 0.3.0](https://github.com/159jho/159jho/raw/refs/heads/main/geomatica/instaladores/GeoSampleLab_0.3.0_QGIS.zip) y consérvalo comprimido.
2. En QGIS, abre **Complementos → Administrar e instalar complementos → Instalar desde ZIP**.
3. Selecciona el archivo, instala el complemento y actívalo. Abre un ortomosaico en un sistema de coordenadas proyectado en metros.
4. En **M1**, revisa las bandas y genera los estratos. En **M2**, usa ese mapa para comparar diseños y preparar los puntos de campo.

**Requisitos.** QGIS 3.40 o posterior con GDAL/OGR, NumPy y Matplotlib. La compatibilidad con QGIS 4 y Qt 6 sigue en evaluación.

**Licencias.** [GPL-3.0-or-later](https://github.com/159jho/159jho/blob/main/geomatica/GeoSampleLab/LICENSE) para el complemento y [SIL OFL 1.1](https://github.com/159jho/159jho/blob/main/geomatica/GeoSampleLab/font/OFL.txt) para IBM Plex Sans.
