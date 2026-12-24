<h1><img src="https://raw.githubusercontent.com/159jho/159jho/main/relieve.svg" width="100%" alt="Jhonsy O. Silva-López · Geomática y teledetección ambiental"></h1>

Soy ingeniero ambiental, docente e investigador de la **UNTRM** y doctorando en la **UNALM**, Perú. Combino imágenes de drones y satélites con mediciones de campo para estudiar los humedales y pastizales de los Andes y la Amazonía.

[ORCID](https://orcid.org/0000-0002-2618-7526) · [Scopus](https://www.scopus.com/authid/detail.uri?authorId=57219024017) · [CTI Vitae](https://ctivitae.concytec.gob.pe/appDirectorioCTI/VerDatosInvestigador.do?id_investigador=96087)

## GeoSampleLab

<img src="https://raw.githubusercontent.com/159jho/159jho/main/geomatica/GeoSampleLab/icon.png" alt="" width="82" align="right">

**¿Dónde tomar muestras de suelo?** Con GeoSampleLab puedes identificar zonas con características espectrales similares en un ortomosaico y comparar diseños de muestreo en QGIS antes de salir al campo.

[**Descargar GeoSampleLab 0.3.0 (ZIP)**](https://github.com/159jho/159jho/raw/refs/heads/main/geomatica/instaladores/GeoSampleLab_0.3.0_QGIS.zip) · [Código y guía](https://github.com/159jho/159jho/tree/main/geomatica/GeoSampleLab)

<details>
<summary>Instalación y primeros pasos en QGIS</summary>

Versión experimental para QGIS 3.40 o posterior con GDAL/OGR, NumPy y Matplotlib. La compatibilidad con QGIS 4 y Qt 6 sigue en evaluación.

1. Conserva el ZIP comprimido. En QGIS, abre **Complementos → Administrar e instalar complementos → Instalar desde ZIP**. Selecciona el archivo y activa GeoSampleLab.
2. Abre un ortomosaico con coordenadas proyectadas en metros. En **M1**, revisa las bandas, delimita el área de interés y genera los estratos espectrales.
3. En **M2**, compara los diseños aleatorio, sistemático y estratificado. Exporta los puntos de muestreo, las tablas y el informe en PDF.

El procesamiento es local. Los estratos orientan la selección de sitios. Para caracterizar el suelo se necesitan mediciones georreferenciadas.

[Licencia del complemento](https://github.com/159jho/159jho/blob/main/geomatica/GeoSampleLab/LICENSE) · [Licencia de IBM Plex Sans](https://github.com/159jho/159jho/blob/main/geomatica/GeoSampleLab/font/OFL.txt)

</details>

## Proyectos de campo y teledetección

| Proyecto | Aplicación |
| :--- | :--- |
| [**GEONUGKA · Aja**](https://github.com/159jho/geonugka) | Delimita potreros con el GPS del celular y estima la carga animal por hectárea útil. [Abrir la aplicación](https://159jho.github.io/geonugka/) |
| [**Incendio de Capilla del Monte**](https://github.com/159jho/incendios-capilla-del-monte-gee) | Con un equipo de Argentina y Perú usamos imágenes Sentinel-2 para estimar la severidad del incendio de 2024 con dNBR y delimitar el área quemada con Random Forest. [Comparar las capas](https://ee-pedropablofuentes133.projects.earthengine.app/view/visualizador-dnbr-vs-random-forest) |
| [**Humedales y coberturas**](https://github.com/159jho/159jho/tree/main/geomatica/humedales-rpas) | Dos scripts de Python para [delimitar un humedal](https://github.com/159jho/159jho/blob/main/geomatica/humedales-rpas/delimitar_humedal.py) a partir de probabilidades y [agrupar coberturas](https://github.com/159jho/159jho/blob/main/geomatica/humedales-rpas/coberturas_rpas.py) de imágenes de dron ya clasificadas. |

## Publicaciones seleccionadas

- [Priorización de turberas altoandinas en la cuenca del Utcubamba mediante FAHP y teledetección](https://doi.org/10.17398/3101-7177.2.285) · *Congresos UEx, Actas de Congresos* (2026).
- [Precisión de la georreferenciación directa con drones y GNSS en entornos urbanos altoandinos](https://doi.org/10.3390/drones6120388) · *Drones* (2022).
