#!/usr/bin/env python3
"""Cartografía de coberturas RPAS para visores privados, Python >= 3.10.

Instalación: python -m pip install numpy rasterio scipy
Ejemplo: python coberturas_rpas.py --clases grupos.tif detalle.tif \
    --rgb orto.tif --bandas 1 2 3 --alfa 4 --salida mapas

Cada mapa de clases es un GeoTIFF de una banda uint8 con 0 reservado para
NoData, CRS proyectado, paleta y etiquetas clase_1, clase_2, ... opcionales.
Los niveles deben tener la misma malla y la misma máscara. Se mantienen los
códigos nativos en PNG indexados, sin interpolar las clases. El JSON contiene
coordenadas, nombres y superficies. Compartirlo requiere autorización.

Si se entregan --probabilidades y --grupos, se calcula un nivel alternativo
sumando las bandas por grupo ANTES de elegir el máximo. Ejemplo de agrupación
de cuatro bandas en dos grupos: --grupos "1,2|3,4". Los grupos se numeran
desde 1, los empates se resuelven a favor del primero. Se compara contra
el primer GeoTIFF sin reemplazarlo. Usar --exigir-coincidencia si procede.
El cálculo parte de predicciones existentes y no entrena un modelo.
"""

import argparse
import json
import math
import warnings
from pathlib import Path

import numpy as np
import rasterio as rio
from rasterio.enums import Resampling
from rasterio.errors import NotGeoreferencedWarning
from rasterio.transform import from_bounds
from rasterio.vrt import WarpedVRT


def mismo_marco(src, ref):
    if (src.crs != ref.crs or src.shape != ref.shape or
            not src.transform.almost_equals(ref.transform, precision=1e-7)):
        raise ValueError("Las mallas o las proyecciones de los rásteres difieren")


def guardar_web(path, datos, driver, paleta=None, **opciones):
    # Los productos web no llevan georreferenciación. El JSON conserva el marco.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with rio.open(path, "w", driver=driver, width=datos.shape[2],
                      height=datos.shape[1], count=len(datos), dtype="uint8",
                      **opciones) as dst:
            dst.write(datos)
            if paleta:
                dst.write_colormap(1, paleta)
        if paleta:
            with rio.open(path) as check:
                tabla = check.colormap(1)
                if (not np.array_equal(check.read(1), datos[0]) or
                        any(tabla.get(k) != v for k, v in paleta.items())):
                    raise ValueError("No se conservaron códigos o colores del mapa")


def exportar_clases(path, ref, nivel, carpeta, superficie, mascara):
    nombre = f"nivel{nivel}"
    with rio.open(path) as src:
        mismo_marco(src, ref)
        if src.count != 1 or src.dtypes[0] != "uint8" or src.nodata not in (0, None):
            raise ValueError("Se requiere una banda uint8 con 0 para NoData")
        arr = src.read(1, masked=True).filled(0)
        if mascara is not None and not np.array_equal(arr > 0, mascara):
            raise ValueError("Los niveles no tienen la misma máscara válida")
        etiquetas = {**src.tags(), **src.tags(1)}
        colores = src.colormap(1)
    frecuencias = np.bincount(arr.ravel(), minlength=256)
    total = int(frecuencias[1:].sum())
    if not total:
        raise ValueError("El mapa no contiene clases válidas")
    filas, tabla = [], {0: (0, 0, 0, 0)}
    for codigo in range(1, 256):
        n = int(frecuencias[codigo])
        if not n:
            continue
        tabla[codigo] = (*colores[codigo][:3], 255)
        filas.append(dict(code=codigo,
                          name=etiquetas.get(f"clase_{codigo}", f"Clase {codigo}"),
                          color="#%02x%02x%02x" % tabla[codigo][:3], pixels=n,
                          ha=round(n * superficie / 10000, 10), pct=n * 100 / total))
    if len({x["color"] for x in filas}) != len(filas):
        raise ValueError("Cada clase requiere un color identificable")
    archivo = carpeta / (nombre + ".png")
    guardar_web(archivo, arr[None], "PNG", tabla, ZLEVEL=8)
    return dict(id=nombre, file=archivo.name, classes=filas), arr, tabla


def exportar_base(args, ref):
    # Marco idéntico al de los mapas, con resolución solo para visualización.
    ancho = min(ref.width, args.ancho)
    alto = round(ancho * ref.height / ref.width)
    if min(ancho, alto) < 1 or max(ancho, alto) > 16383:
        raise ValueError("Tamaño incompatible con WebP")
    destino = from_bounds(*ref.bounds, ancho, alto)
    indices = list(args.bandas) + ([args.alfa] if args.alfa else [])
    opciones = {} if args.piramide is None else {"overview_level": args.piramide}
    with rio.open(args.rgb, **opciones) as src:
        if not src.crs or not all(1 <= i <= src.count for i in indices):
            raise ValueError("Compruebe el CRS y las bandas del ortomosaico")
        with WarpedVRT(src, crs=ref.crs, width=ancho, height=alto,
                       transform=destino, resampling=Resampling.bilinear,
                       dtype="float32", nodata=float("nan")) as orto:
            bandas = orto.read(indices)
    valida = np.isfinite(bandas).all(axis=0)
    if args.alfa:
        valida &= bandas[3] > args.umbral_alfa
    if not valida.any():
        raise ValueError("El ortomosaico no cubre el mapa")
    inferior, superior = args.rango
    if superior <= inferior:
        raise ValueError("El máximo del intervalo debe superar al mínimo")
    rgba = np.zeros((4, alto, ancho), dtype=np.uint8)
    for i in range(3):
        canal = (bandas[i, valida] - inferior) * 255 / (superior - inferior)
        rgba[i, valida] = np.clip(np.rint(canal), 0, 255).astype(np.uint8)
    rgba[3, valida] = 255
    archivo = args.salida / "base.webp"
    guardar_web(archivo, rgba, "WEBP", QUALITY=args.calidad)
    return dict(file=archivo.name, width=ancho, height=alto, bands=args.bandas,
                alphaBand=args.alfa, alphaThreshold=args.umbral_alfa,
                range=args.rango, resampling="bilinear", overview=args.piramide)


def agrupar(args, ref, original, paleta, area_celda):
    """Agregación probabilística y control de diferencias a resolución nativa."""
    from scipy import ndimage as ndi

    grupos = [[int(i) for i in s.split(",")] for s in args.grupos.split("|")]
    if any(i not in paleta for i in range(1, len(grupos) + 1)):
        raise ValueError("Faltan en la paleta los códigos consecutivos de grupos")
    salida = np.zeros(ref.shape, dtype=np.uint8)
    with rio.open(args.probabilidades) as prob:
        mismo_marco(prob, ref)
        if sorted(sum(grupos, [])) != list(range(1, prob.count + 1)):
            raise ValueError("Cada banda debe pertenecer a un único grupo")
        for _, ventana in ref.block_windows(1):
            datos = prob.read(window=ventana, masked=True)
            valido = original[ventana.toslices()] > 0
            if not valido.any():
                continue
            p = datos[:, valido]
            if np.ma.getmaskarray(p).any() or not np.isfinite(p.data).all() or (p.data < 0).any():
                raise ValueError("Probabilidades incompletas en el dominio de referencia")
            suma = np.stack([p.data[np.array(g) - 1].sum(axis=0, dtype=np.float64)
                             for g in grupos])
            if (suma.sum(axis=0) <= 0).any():
                raise ValueError("Una celda tiene probabilidad total nula")
            salida[ventana.toslices()][valido] = suma.argmax(axis=0) + 1

    # La clase presente gana los empates locales. Los vacíos no votan.
    if args.moda > 1:
        kernel = np.ones((args.moda, args.moda), dtype=np.uint16)
        maximo = np.zeros(ref.shape, dtype=np.uint16)
        nueva = salida.copy()
        for grupo in range(1, len(grupos) + 1):
            votos = ndi.correlate((salida == grupo).astype(np.uint16), kernel,
                                  mode="constant", cval=0)
            cambio = (votos > maximo) | ((votos == maximo) & (salida == grupo))
            nueva[cambio] = grupo
            np.maximum(maximo, votos, out=maximo)
        nueva[original == 0] = 0
        salida = nueva
        del votos, maximo, cambio

    # Componentes pequeñas: vecino más próximo de un parche admisible.
    umbral = math.ceil(round(args.min_m2 / area_celda, 9))
    if umbral > 1:
        retirar = np.zeros(ref.shape, dtype=bool)
        for grupo in range(1, len(grupos) + 1):
            etiquetas, _ = ndi.label(salida == grupo, np.ones((3, 3), dtype=bool))
            tamanos = np.bincount(etiquetas.ravel())
            tamanos[0] = umbral
            retirar |= tamanos[etiquetas] < umbral
            del etiquetas, tamanos
        if retirar.any():
            sin_fuente = retirar | (salida == 0)
            if sin_fuente.all():
                raise ValueError("Ningún parche alcanza el tamaño mínimo")
            vecinos = ndi.distance_transform_edt(sin_fuente, return_distances=False,
                                                  return_indices=True)
            salida[retirar] = salida[tuple(vecinos[:, retirar])]
    distintos = int(np.count_nonzero(salida != original))
    if distintos and args.exigir_coincidencia:
        raise ValueError(f"El agrupamiento difiere en {distintos} celdas")
    ruta = args.salida / "agrupado.tif"
    with rio.open(ruta, "w", driver="GTiff", crs=ref.crs, transform=ref.transform,
                  height=ref.height, width=ref.width, count=1, dtype="uint8",
                  nodata=0, compress="deflate", tiled=True) as dst:
        dst.write(salida, 1)
        dst.write_colormap(1, paleta)
        dst.update_tags(1, **{k: v for k, v in ref.tags(1).items() if k.startswith("clase_")})
    return dict(file=ruta.name, groups=grupos, modeWindow=args.moda,
                minPatchM2=args.min_m2, differingPixels=distintos,
                agreement=1.0 - distintos / np.count_nonzero(original))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clases", nargs="+", type=Path, required=True)
    ap.add_argument("--rgb", type=Path, required=True)
    ap.add_argument("--bandas", nargs=3, type=int, default=[1, 2, 3])
    ap.add_argument("--alfa", type=int)
    ap.add_argument("--umbral-alfa", type=float, default=0)
    ap.add_argument("--rango", nargs=2, type=float, default=[0, 255])
    ap.add_argument("--ancho", type=int, default=2000)
    ap.add_argument("--calidad", type=int, default=88)
    ap.add_argument("--piramide", type=int, help="Índice GDAL de la pirámide RGB, desde 0")
    ap.add_argument("--salida", type=Path, required=True)
    ap.add_argument("--probabilidades", type=Path, help="Una banda por clase en escala común")
    ap.add_argument("--grupos", help="Bandas separadas por coma, grupos por barra vertical")
    ap.add_argument("--moda", type=int, default=1)
    ap.add_argument("--min-m2", type=float, default=0)
    ap.add_argument("--exigir-coincidencia", action="store_true")
    args = ap.parse_args()
    if bool(args.probabilidades) != bool(args.grupos):
        ap.error("Usar --probabilidades y --grupos juntos")
    if not args.probabilidades and (args.exigir_coincidencia or args.moda != 1 or args.min_m2):
        ap.error("El control y los filtros requieren --probabilidades")
    if not 1 <= args.moda <= 255 or args.moda % 2 == 0 or args.min_m2 < 0:
        ap.error("Utilice una ventana impar positiva y un área no negativa")
    if not 1 <= args.calidad <= 100:
        ap.error("La calidad WebP debe estar entre 1 y 100")
    args.salida.mkdir(parents=True, exist_ok=True)
    with rio.open(args.clases[0]) as ref:
        if not ref.crs or not ref.crs.is_projected or ref.crs.linear_units_factor[1] != 1:
            ap.error("El CRS debe ser proyectado en metros")
        t = ref.transform
        if t.b or t.d or t.a <= 0 or t.e >= 0 or not math.isclose(t.a, -t.e):
            ap.error("Se necesitan píxeles cuadrados con norte arriba")
        superficie = abs(t.determinant)
        capas, mascara = [], None
        for i, path in enumerate(args.clases, start=1):
            capa, datos, colores = exportar_clases(path, ref, i, args.salida, superficie, mascara)
            capas.append(capa)
            if i == 1:
                mascara = datos > 0
                primero, paleta = datos, colores
        n = int(mascara.sum())
        informe = dict(crs=ref.crs.to_string(), bounds=list(ref.bounds),
                       width=ref.width, height=ref.height, pixel_m=round(t.a, 10),
                       pixels=n, ha=round(n * superficie / 10000, 10),
                       nodata=0, layers=capas, base=exportar_base(args, ref))
        if args.grupos:
            informe["regrouping"] = agrupar(args, ref, primero, paleta, superficie)
    (args.salida / "datos.json").write_text(
        json.dumps(informe, indent=2, ensure_ascii=False, allow_nan=False) + "\n",
        encoding="utf-8")
    print(f"{n:,} píxeles clasificados. Salida: {args.salida}")


if __name__ == "__main__":
    main()
