#!/usr/bin/env python3
"""Recalcula dos delimitaciones a partir de una predicción existente.

La salida analítica aplica el umbral al ráster de probabilidad y luego la
máscara de corte. La cartográfica intersecta dos geometrías vectoriales.
No entrena un bosque nuevo ni entrega una validación de campo independiente.
Las bandas R, G y B son GeoTIFF individuales y deben compartir la malla de
la predicción. El SRC de trabajo debe ser proyectado en metros y sin giro.
Todas las salidas son para uso local. No subir resultados ni fuentes al repositorio.
"""
from __future__ import annotations

import argparse
import csv
import json
import warnings
from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio as rio
from rasterio.features import geometry_mask
from rasterio.errors import NotGeoreferencedWarning
from shapely import union_all

PALETTE = ("#40326E", "#405E96", "#278A99", "#24AA87", "#87CE67", "#F5E455")
FILL, RAW, STROKE = "#13C9AF", "#FBBF42", "#073D3A"


def arguments():
    cli = argparse.ArgumentParser(description=__doc__)
    for k, help_text in [
        ("probabilidad", "GeoTIFF con valores de 0 a 1 y NoData declarado."),
        ("limite", "Polígono que restringe el corte."),
        ("suavizado", "Polígono suavizado anterior al corte."),
        ("salida", "Directorio local para todos los resultados."),
    ]:
        cli.add_argument("--" + k, type=Path, required=True, help=help_text)
    cli.add_argument("--rgb", nargs=3, type=Path, required=True, metavar=("ROJO", "VERDE", "AZUL"))
    cli.add_argument("--umbral", type=float, required=True,
                     help="Umbral del ajuste a precisión completa, sin redondear para presentación.")
    cli.add_argument("--control-raster", type=Path, help="Máscara analítica final para cotejo píxel a píxel.")
    cli.add_argument("--control-vector", type=Path, help="Polígono final de referencia para verificar el corte.")
    cli.add_argument("--oof", type=Path, help="CSV opcional con rol, y, p_oof_media para revisión cruzada.")
    args = cli.parse_args()
    if not 0 < args.umbral < 1:
        cli.error("El umbral debe estar entre 0 y 1.")
    sources = [args.probabilidad, *args.rgb, args.limite, args.suavizado,
               args.control_raster, args.control_vector, args.oof]
    if any(s and s.resolve().parent == args.salida.resolve() for s in sources):
        cli.error("Elija un directorio de salida distinto de las carpetas de entrada.")
    return args


def rgb(code):
    return tuple(bytes.fromhex(code.lstrip("#")))


def read_band(file, ref):
    with rio.open(file) as src:
        if src.count != 1 or src.crs != ref.crs or src.shape != ref.shape or not src.transform.almost_equals(ref.transform, precision=1e-7):
            raise ValueError(f"Malla distinta en {file.name}: alinee los datos antes del análisis.")
        return np.ma.masked_invalid(src.read(1, masked=True))


def polygon(file, crs):
    frame = gpd.read_file(file)
    if not frame.crs or frame.empty:
        raise ValueError(f"{file.name} carece de geometría o de SRC.")
    geo = frame.to_crs(crs).geometry
    if not geo.is_valid.all() or geo.is_empty.any() or not geo.geom_type.isin(["Polygon", "MultiPolygon"]).all():
        raise ValueError(f"Las geometrías de {file.name} deben ser polígonos válidos.")
    return union_all(geo.to_numpy())


def parts(obj):
    if obj.geom_type == "Polygon":
        return [obj]
    if obj.geom_type == "MultiPolygon":
        return list(obj.geoms)
    raise ValueError(f"El corte debe producir polígonos, se obtuvo {obj.geom_type}.")


def vector_svg(features, ref, file):
    """Transforma coordenadas proyectadas a columnas y filas, sin ubicar el sitio."""
    inv = ~ref.transform
    pieces = []
    for piece in features:
        for ring in (piece.exterior, *piece.interiors):
            p = np.array([inv * (x, y) for x, y, *_ in ring.coords])
            pieces.append("M" + " ".join(f"{x:.2f},{y:.2f}" for x, y in p) + "Z")
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{ref.width}" height="{ref.height}" '
           f'viewBox="0 0 {ref.width} {ref.height}"><path d="{"".join(pieces)}" fill="none" '
           f'stroke-linejoin="round" stroke="{STROKE}" stroke-width="4"/>'
           f'<path d="{"".join(pieces)}" fill="none" stroke="#FFFFFF" stroke-width="1.6" '
           'stroke-linejoin="round"/></svg>')
    file.write_text(svg, encoding="utf-8")


def web_layer(file, bands):
    kind = "WEBP" if file.suffix == ".webp" else "PNG"
    options = {"quality": 91} if kind == "WEBP" else {"zlevel": 7}
    # Las capas del visor usan la malla de píxeles de la matriz original.
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with rio.open(file, "w", driver=kind, dtype="uint8", count=bands.shape[0],
                      height=bands.shape[1], width=bands.shape[2], **options) as dst:
            dst.write(bands)


def solid(file, inside, color):
    out = np.zeros((4, *inside.shape), "uint8")
    out[:3, inside] = np.array(rgb(color), "uint8")[:, None]
    out[3, inside] = 255
    web_layer(file, out)


def background(files, ref, out):
    """Composición de color natural para visualización; no altera los GeoTIFF."""
    ras = [read_band(path, ref) for path in files]
    mask = ~np.logical_or.reduce([np.ma.getmaskarray(x) for x in ras])
    result = np.zeros((4, *ref.shape), "uint8")
    arrays = np.stack([i.data[mask] for i in ras]).astype("float32")
    lower = np.percentile(arrays, 0.4, axis=1)[:, None]
    upper = np.percentile(arrays, 99.6, axis=1)[:, None]
    if np.any(upper <= lower):
        raise ValueError("Sin variabilidad suficiente para el compuesto RGB.")
    # Corrección moderada para conservar las diferencias entre bandas.
    lo = np.mean(lower) * 0.48 + lower * 0.52
    hi = np.mean(upper) * 0.36 + upper * 0.64
    fraction = np.clip((arrays - lo) / (hi - lo), 0, 1)
    result[:3, mask] = np.rint(255 * fraction ** 0.77).astype("uint8")
    result[3, mask] = 255
    web_layer(out / "base.webp", result)


def score(rows, threshold):
    """AUC de Mann–Whitney con empates y métricas a umbral fijo."""
    y = np.array([int(r["y"]) for r in rows])
    p = np.array([float(r["p_oof_media"]) for r in rows])
    if set(y) != {0, 1} or not np.all((p >= 0) & (p <= 1)):
        raise ValueError("Etiquetas o probabilidades no válidas para evaluar.")
    positive, negative = p[y == 1], np.sort(p[y == 0])
    lower = np.searchsorted(negative, positive, side="left")
    upper = np.searchsorted(negative, positive, side="right")
    auc = (lower + upper).mean() / (2 * len(negative))
    tp, fp = int((positive >= threshold).sum()), int((negative >= threshold).sum())
    fn, tn = len(positive) - tp, len(negative) - fp
    return {"n": len(rows), "VP": tp, "VN": tn, "FP": fp, "FN": fn,
            "AUC": float(auc), "F1": 2 * tp / (2 * tp + fp + fn),
            "sensibilidad": tp / len(positive), "especificidad": tn / len(negative),
            "TSS": tp / len(positive) + tn / len(negative) - 1,
            "exactitud": (tp + tn) / len(rows)}


def evaluate(file, threshold):
    with file.open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    return {kind: score([r for r in rows if r["rol"] in {"presencia", label}], threshold)
            for kind, label in [("E1", "pseudoausencia"), ("E2", "ausencia_evaluacion")]}


def calculate(opts):
    out = opts.salida
    out.mkdir(exist_ok=True, parents=True)
    t = opts.umbral
    with rio.open(opts.probabilidad) as ref:
        if not ref.crs or not ref.crs.is_projected or not np.isclose(ref.crs.linear_units_factor[1], 1.0):
            raise ValueError("Se necesita un SRC proyectado en metros.")
        if not (ref.transform.a > 0 > ref.transform.e and ref.transform.b == ref.transform.d == 0):
            raise ValueError("Se requiere malla orientada al norte sin rotación.")
        resolution = ref.res
        unit = resolution[0] * resolution[1] / 10000
        raw = read_band(opts.probabilidad, ref)
        valid = ~np.ma.getmaskarray(raw)
        p = raw.data if np.issubdtype(raw.dtype, np.floating) else raw.data.astype("float64")
        if not valid.any() or np.any((p[valid] < 0) | (p[valid] > 1)):
            raise ValueError("Los valores de probabilidad deben estar entre 0 y 1.")
        limit, smooth = (polygon(g, ref.crs) for g in (opts.limite, opts.suavizado))
        cut = smooth.intersection(limit)
        if cut.is_empty:
            raise ValueError("La intersección está vacía.")
        geoms = parts(cut)
        def rasterize(shape):
            return geometry_mask([shape], ref.shape, ref.transform, invert=True, all_touched=False)
        in_limit, mapped = rasterize(limit), rasterize(cut)
        wet = valid & (p >= t)
        analytic = wet & in_limit
        validation = {}
        if opts.control_raster:
            control = read_band(opts.control_raster, ref)
            compare = np.ma.filled(control, 0) != analytic
            mismatch = int(np.sum(compare | (valid != ~np.ma.getmaskarray(control))))
            if mismatch:
                raise ValueError(f"El control difiere en {mismatch} píxeles. Revise umbral, perímetro y NoData.")
            validation["pixeles_diferentes"] = mismatch
        if opts.control_vector:
            expected = polygon(opts.control_vector, ref.crs)
            diff = cut.symmetric_difference(expected).area
            if diff > 1e-5:
                raise ValueError(f"El polígono de control difiere en {diff:.6f} m².")
            validation["diferencia_simetrica_m2"] = diff

        profile = dict(driver="GTiff", dtype="uint8", count=1, width=ref.width, height=ref.height,
                       crs=ref.crs, transform=ref.transform, nodata=255, compress="deflate")
        with rio.open(out / "mascara.tif", "w", **profile) as dst:
            dst.write(np.where(valid, analytic.astype("uint8"), 255).astype("uint8"), 1)
        gpd.GeoDataFrame({"area_ha": [cut.area / 1e4]}, geometry=[cut], crs=ref.crs).to_file(
            out / "corte.geojson", driver="GeoJSON", RFC7946="YES", COORDINATE_PRECISION=9)
        vector_svg(geoms, ref, out / "contorno.svg")
        solid(out / "cartografia.png", mapped, FILL)
        solid(out / "analitica.png", analytic, RAW)
        background(opts.rgb, ref, out)

        # Clases ordenadas, con un borde explícito en el umbral del modelo.
        bounds = [0, t * 0.58, t, t + (1 - t) * 0.25, t + (1 - t) * 0.55, t + (1 - t) * 0.77, 1]
        if 0.20 < t < 0.50:
            bounds = [0, 0.20, t, 0.50, 0.70, 0.85, 1]
        band = np.digitize(p, np.asarray(bounds[1:-1], dtype=p.dtype))
        color = np.zeros((4, *ref.shape), "uint8")
        ramp = []
        for idx, paint in enumerate(PALETTE):
            member = valid & (band == idx)
            color[:3, member] = np.asarray(rgb(paint))[:, None]
            color[3, member] = 255
            ramp.append({"desde": bounds[idx], "hasta": bounds[idx + 1], "color": paint,
                         "pixeles": int(member.sum()), "ha": float(member.sum() * unit)})
        web_layer(out / "probabilidad.png", color)

        # Codificación para consulta JS 1:1. No redimensionar ni comprimir con pérdidas.
        # p = (256*R + G) / 10000. B contiene cuatro indicadores. A=0 es NoData.
        code = np.rint(np.where(valid, p, 0) * 10000).astype("uint16")
        flags = (wet.astype("uint8") + 2 * analytic.astype("uint8") +
                 4 * mapped.astype("uint8") + 8 * in_limit.astype("uint8"))
        sample = np.stack([code >> 8, code & 255, flags, valid * 255]).astype("uint8")
        web_layer(out / "muestreo.png", sample)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", NotGeoreferencedWarning)
            with rio.open(out / "muestreo.png") as check:
                if not np.array_equal(check.read(), sample):
                    raise ValueError("Se alteraron los valores al codificar el ráster de consulta.")
        stats = {
            "estado": "Delimitación preliminar", "width": ref.width, "height": ref.height,
            "crs": ref.crs.to_string(), "resolucion_m": resolution, "umbral": t,
            "pixel_ha": unit, "n_validos": int(valid.sum()), "area_valida_ha": float(valid.sum() * unit),
            "n_analiticos": int(analytic.sum()), "area_analitica_ha": float(analytic.sum() * unit),
            "area_analitica_previa_ha": float(wet.sum() * unit), "color_analitica": RAW,
            "area_limite_ha": limit.area / 1e4, "area_suavizada_ha": smooth.area / 1e4,
            "area_cartografica_ha": cut.area / 1e4, "color_cartografia": FILL,
            "n_cartografia_rasterizada": int(mapped.sum()),
            "n_probabilidad_sobre_umbral_inclusivo": int(wet.sum()),
            "error_maximo_muestreo": float(np.max(np.abs(code[valid] / 10000 - p[valid]))),
            "partes": len(geoms), "huecos": sum(len(poly.interiors) for poly in geoms),
            "perimetro_total_km": cut.length / 1000,
            "perimetro_exterior_km": sum(poly.exterior.length for poly in geoms) / 1000,
            "area_solo_vector_sin_probabilidad_pixeles": int(np.sum(mapped & ~valid)),
            "clases_probabilidad": ramp, "control": validation,
            "observacion": "Las áreas analíticas proceden del recuento de píxeles. Las cartográficas proceden de la geometría vectorial suavizada y recortada.",
        }
        if opts.oof:
            stats["metricas"] = evaluate(opts.oof, t)
            stats["alcance"] = "Evaluación fuera de pliegue. E1 compara presencias con pseudoausencias. E2 compara presencias con ausencias revisadas. No representa una prueba externa."
        (out / "datos.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")
        print("Superficies (ha):", "analítica", round(stats["area_analitica_ha"], 4), "cartográfica", round(cut.area / 1e4, 4))
        print("Controles:", validation)


if __name__ == "__main__":
    with rio.Env(GDAL_PAM_ENABLED="NO"):
        calculate(arguments())
