"""Semivariograma exploratorio y kriging ordinario puntual para GeoSampleLab.

Entrada: una sola variable en sitios distintos, mismas unidades, profundidad,
fecha o campaña comparable y soporte de muestreo. Coordenadas proyectadas en m.
El cálculo supone media constante e isotropía, que requieren revisión externa.
El código utiliza solo NumPy. Pensado para centenares de muestras, no píxeles.

Método: semivariograma omnidireccional con 12 intervalos hasta la mitad de la
distancia máxima observada. Mínimos cuadrados con pesos N(h), equivalentes
al tipo 1 de fit.variogram en gstat. No se estima anisotropía ni tendencia.
Referencias: https://cran.r-project.org/web/packages/gstat/refman/gstat.html
y Webster & Oliver (1992), Sample adequately to estimate variograms of soil
properties, Journal of Soil Science, 43, 177–192. Los filtros de este
prototipo son criterios operativos, nunca reglas universales de muestreo.
"""
import numpy as np

MODELS = ("spherical", "exponential", "gaussian")
_LOG20 = np.log(20.0)

# Pares y matriz densa de kriging consumen O(n²) memoria. Los ajustes y la
# validación requieren varias factorizaciones O(n³). Controlar ANTES de crear
# matrices. El límite no expresa un tamaño óptimo de muestra.
MAX_SITES = 1000
MAX_GRID_POINTS = 250_000
_LIMIT_MSG = ("Esta versión admite hasta 1000 ubicaciones para kriging global. "
              "Para conjuntos mayores, use un método local con vecindarios "
              "justificados. El programa no recorta datos de forma automática.")


def _shape(h, reach, family):
    """Fracción de la contribución estructural alcanzada en la distancia h."""
    u = np.asarray(h, dtype=float) / reach
    if family == "spherical":
        t = np.minimum(u, 1.0)
        return t * (1.5 - 0.5*t*t)
    if family == "exponential":
        return -np.expm1(-_LOG20*u)
    if family == "gaussian":
        return -np.expm1(-_LOG20*u*u)
    raise ValueError("Familia de semivariograma desconocida.")


def curve(h, model):
    """γ(0)=0. A la derecha de 0, γ(h)=C0+C·f(h/a).

    a es el alcance exacto esférico. Para los modelos asintóticos a denota
    la distancia al 95 % de la contribución C, medida desde C0.
    """
    h = np.asarray(h, dtype=float)
    if (h < 0).any() or model["range"] <= 0:
        raise ValueError("Las distancias deben ser no negativas y el alcance positivo.")
    fraction = _shape(h, model["range"], model["name"])
    return np.where(h == 0, 0., model["nugget"] + model["partial_sill"]*fraction)


def _data(xy, z):
    if len(xy) > MAX_SITES or len(z) > MAX_SITES:
        raise ValueError(_LIMIT_MSG)
    xy, z = np.asarray(xy, float), np.asarray(z, float)
    if len(xy) == 0 and xy.shape == (0,):
        xy = xy.reshape((0, 2))
    if xy.shape != (len(z), 2) or z.ndim != 1:
        raise ValueError("Se requieren coordenadas de forma n × 2 y una variable de longitud n.")
    if not np.isfinite(xy).all() or not np.isfinite(z).all():
        raise ValueError("Hay valores no finitos. Revise la depuración y documente las exclusiones.")
    if len(np.unique(xy, axis=0)) < len(xy):
        raise ValueError("Coordenadas repetidas. Separe las campañas y revise las réplicas.")
    return xy, z


def _distance(a, b):
    return np.hypot(a[:, 0, None]-b[None, :, 0], a[:, 1, None]-b[None, :, 1])


def _empirical(xy, z, bins=12):
    """Estimador de Matheron, cada pareja de sitios se contabiliza una sola vez."""
    i, j = np.triu_indices(len(z), 1)
    h = np.hypot(xy[i, 0]-xy[j, 0], xy[i, 1]-xy[j, 1])
    cutoff = float(h.max()/2)
    width = cutoff/bins
    keep = h <= cutoff
    h, i, j = h[keep], i[keep], j[keep]
    group = np.minimum((h/width).astype(int), bins-1)
    count = np.bincount(group, minlength=bins)
    idx = np.nonzero(count)[0]
    hbars = np.bincount(group, weights=h, minlength=bins)[idx] / count[idx]
    square = (z[i]-z[j])**2 * 0.5
    gamma = np.bincount(group, weights=square, minlength=bins)[idx] / count[idx]
    return dict(cutoff=cutoff, bin_width=width, bin_id=(idx+1).tolist(),
                distance=hbars.tolist(), gamma=gamma.tolist(), pairs=count[idx].tolist(),
                all_pairs=len(z)*(len(z)-1)//2, used_pairs=int(count.sum()))


def _fit(emp, family):
    """Búsqueda unidimensional y WLS no negativo con pesos relativos N(h).

    Para cada alcance, resuelve el ajuste lineal en C0 y C. Evalúa las
    soluciones de borde si se activa alguna restricción de no negatividad.
    """
    h, g, n = (np.asarray(emp[k], float) for k in ("distance", "gamma", "pairs"))
    w = n/n.sum()
    reaches = np.geomspace(emp["bin_width"]*.5, emp["cutoff"]*2, 361)
    f = _shape(h[None, :], reaches[:, None], family)
    fx = (w*f).sum(axis=1)
    gy = (w*g).sum()
    f2 = (w*f*f).sum(axis=1)
    fg = (w*g*f).sum(axis=1)
    denom = (w*(f-fx[:, None])**2).sum(axis=1)
    c = np.divide(fg-fx*gy, denom, out=np.zeros_like(fx), where=denom > 1e-12)
    c = np.maximum(c, 0.)
    c0 = gy-c*fx
    c = np.where(c0 < 0, fg/f2, c)
    c0 = np.maximum(c0, 0.)
    mse = (w*(g-c0[:, None]-c[:, None]*f)**2).sum(axis=1)
    k = int(mse.argmin())
    a, c0, c = float(reaches[k]), float(c0[k]), float(c[k])
    sill = c0+c
    flat = (w*(g-gy)**2).sum()
    gain = 1-float(mse[k]/flat) if flat > 0 else 0.
    # Salvaguardas internas para la maqueta, no umbrales de significación.
    flags = []
    if sill <= 0 or c <= .05*sill or gain < .10:
        flags.append("Señal espacial débil frente a un semivariograma plano.")
    if (h < a).sum() < 2:
        flags.append("Faltan intervalos por debajo del alcance estimado.")
    if (h >= a).sum() < 2:
        flags.append("Faltan intervalos que permitan comprobar la meseta.")
    if len(h) < 6 or (n >= 10).sum() < 6:
        flags.append("Hay menos de seis intervalos con al menos diez pares.")
    return dict(name=family, nugget=c0, partial_sill=c, sill=sill,
                range=a, range_type="exact" if family == "spherical" else "95pct",
                fit_rmse=float(np.sqrt(mse[k])), stable=not flags, flags=flags,
                fit_gain=gain, cv_rmse=None, cv_mae=None, cv_me=None,
                fold_warnings=[], cv_predictions=[])


def predict_ok(xy, z, model, grid_xy):
    """Predicción puntual por kriging ordinario global y error estándar del modelo.

    Se incluye la pepita en la varianza puntual de una localización nueva.
    En sitios coincidentes se reproduce el dato. No incluye incertidumbre
    paramétrica, de tendencia, selección de modelo ni error de geolocalización.
    El usuario define el dominio de predicción y su máscara.
    """
    xy, z = _data(xy, z)
    if len(grid_xy) > MAX_GRID_POINTS:
        raise ValueError("Hasta 250 000 ubicaciones de predicción por llamada. "
                         "Divida la malla en ventanas y conserve el mismo modelo.")
    grid = np.asarray(grid_xy, float)
    if grid.ndim != 2 or grid.shape[1] != 2 or not np.isfinite(grid).all():
        raise ValueError("La malla debe contener coordenadas finitas de forma m × 2.")
    if len(z) < 2 or model is None or not model["sill"] > 0:
        raise ValueError("Se requiere un ajuste admisible y al menos dos valores distintos.")
    # Sistema de covarianza normalizado por la meseta total para estabilidad.
    scale = float(model["sill"])
    A = np.ones((len(z)+1, len(z)+1))
    A[-1, -1] = 0.
    A[:-1, :-1] = 1.-curve(_distance(xy, xy), model)/scale
    if np.linalg.cond(A) > 1e12:
        raise np.linalg.LinAlgError("Sistema de kriging mal condicionado.")
    inverse = np.linalg.solve(A, np.eye(len(A)))
    mu, se = np.empty(len(grid)), np.empty(len(grid))
    # Lotes de hasta 500 mil distancias ≈ 4 MB por matriz temporal float64.
    # Se mantiene fijo el sistema para todos los lotes.
    step = max(1, min(8192, 500_000 // len(z)))
    for start in range(0, len(grid), step):
        section = slice(start, start + step)
        g = grid[section]
        rhs = np.ones((len(z)+1, len(g)))
        rhs[:-1] = 1.-curve(_distance(xy, g), model)/scale
        sol = inverse @ rhs
        mu[section] = z @ sol[:-1]
        var = 1.-np.sum(rhs * sol, axis=0)
        if var.min() < -1e-6:
            raise np.linalg.LinAlgError("Varianza negativa de kriging. Revise el ajuste.")
        se[section] = np.sqrt(scale*np.maximum(0., var))
    return mu, se


def _metrics(pred, z):
    e = pred-z
    return dict(cv_rmse=float(np.sqrt(np.mean(e*e))), cv_mae=float(np.abs(e).mean()),
                cv_me=float(e.mean()), cv_predictions=pred.tolist())


def fit_soil(xy, z):
    """Diagnóstico isotrópico y comparación por cuatro cuadrantes espaciales.

    Los ejes pasan por las medianas X e Y. Los modelos se reajustan en el
    entrenamiento de cada partición. El RMSE conjunto pondera igual cada
    observación. Es una comparación interna, no validación externa ni estimación
    insesgada del desempeño del ganador. Los controles de estabilidad previenen
    extrapolaciones obvias y no reemplazan el juicio geoestadístico.
    """
    xy, z = _data(xy, z)
    n = len(z)
    out = dict(status="insufficient", warnings=[], n=n, cutoff=None, bin_width=None,
               distance=[], gamma=[], pairs=[], models=[], selected=None,
               baseline_rmse=None, fold_ids=[], cv_predictions=[],
               all_pairs=n*(n-1)//2, used_pairs=0, bin_id=[])
    warn = out["warnings"].append
    if n < 2:
        warn("Se requieren al menos dos ubicaciones para calcular diferencias.")
        return out
    out.update(_empirical(xy, z))
    if np.ptp(z) == 0:
        out["status"] = "constant"
        warn("Los valores son idénticos. No se puede identificar un alcance.")
        return out
    if n < 50 or len(out["pairs"]) < 6:
        out["status"] = "exploratory"
        warn("Este prototipo limita el análisis a los pares observados con menos de 50 "
             "sitios o seis intervalos ocupados. Es una cautela operativa. "
             "Considere pares cercanos y distancias intermedias en una campaña adicional.")
        return out
    if n < 100:
        warn("Menos de 100 sitios. Revise la estabilidad de los parámetros y los pares cercanos.")
    if out["bin_id"][0] > 1 or out["pairs"][0] < 15:
        warn("Pocos pares a corta distancia. Interprete la pepita con cautela.")
    out["models"] = [_fit(out, name) for name in MODELS]
    out["status"] = "unresolved"
    fid = 1 + (xy[:, 0] >= np.median(xy[:, 0])).astype(int) + 2*(xy[:, 1] >= np.median(xy[:, 1]))
    out["fold_ids"] = fid.tolist()
    if min(np.bincount(fid, minlength=5)[1:]) < 3:
        warn("Algún cuadrante tiene menos de tres puntos. Revise las particiones espaciales.")
        return out
    groups = []
    baseline = np.empty(n)
    for q in (1, 2, 3, 4):
        train, test = fid != q, fid == q
        emp = _empirical(xy[train], z[train])
        if np.ptp(z[train]) == 0 or len(emp["pairs"]) < 6:
            warn("En una partición hay información insuficiente para reajustar el semivariograma.")
            return out
        groups.append((q, train, test, emp))
        baseline[test] = z[train].mean()
    out["baseline_rmse"] = _metrics(baseline, z)["cv_rmse"]
    for m in out["models"]:
        pred = np.empty(n)
        for q, train, test, emp in groups:
            current = _fit(emp, m["name"])
            if not current["stable"]:
                m["fold_warnings"].append(dict(fold=q, flags=current["flags"]))
            try:
                pred[test], _ = predict_ok(xy[train], z[train], current, xy[test])
            except (ValueError, np.linalg.LinAlgError):
                m["flags"].append("Sin predicción numéricamente estable en un pliegue.")
                m["stable"] = False
                break
        else:
            m.update(_metrics(pred, z))
            if m["stable"]:
                # Verificar también la resolubilidad del sistema para el conjunto completo.
                try:
                    predict_ok(xy, z, m, xy[:1])
                except np.linalg.LinAlgError:
                    m["flags"].append("Sistema completo mal condicionado.")
                    m["stable"] = False
    candidates = [m for m in out["models"] if m["stable"] and m["cv_rmse"] is not None]
    if not candidates:
        warn("Ninguna familia superó los controles de estabilidad para el conjunto completo. "
             "Conserve el mapa de observaciones, revise la tendencia, la anisotropía y "
             "el número de pares a distintas distancias antes de interpolar.")
        return out
    winner = min(candidates, key=lambda m: m["cv_rmse"])
    if winner["cv_rmse"] >= out["baseline_rmse"]:
        warn("El menor RMSE admisible no mejora la media de entrenamiento. "
             "Se omite el mapa automático. Revise el dominio, las particiones y la "
             "distribución de las muestras antes de proponer otras predicciones.")
        return out
    out.update(status="ok", selected=winner, cv_predictions=winner["cv_predictions"])
    if winner["fold_warnings"]:
        warn("Hubo ajustes débiles al retirar cuadrantes. Revise la sensibilidad del modelo.")
    return out


def _read_sites(path, frame, variable):
    """CSV de una campaña, con coordenadas proyectadas y una variable por sitio."""
    import csv

    column = variable.casefold()
    if column in {"id", "x", "y"}:
        raise ValueError("Seleccione una variable distinta de las columnas id, x e y.")
    points, values, ids = [], [], set()
    with path.open(encoding="utf-8-sig", newline="") as fp:
        head = fp.readline()
        fp.seek(0)
        data = csv.DictReader(fp, delimiter=";" if ";" in head else ",")
        cols = [name.strip().casefold() for name in (data.fieldnames or [])]
        if len(set(cols)) != len(cols):
            raise ValueError("Hay nombres de columna repetidos en el CSV.")
        if not {"id", "x", "y", column} <= set(cols):
            raise ValueError(f"La tabla necesita columnas id, x, y y «{variable}» en el SRC del ráster.")
        data.fieldnames = cols
        for i, row in enumerate(data, 2):
            if len(points) >= MAX_SITES:
                raise ValueError(_LIMIT_MSG)
            if None in row:
                raise ValueError(f"Sobran columnas en la fila {i}. Para decimales con coma, separe con «;».")
            try:
                x, y, z = (float(row[k].strip().replace(",", ".")) for k in ("x", "y", column))
                uid = row["id"].strip()
            except (AttributeError, ValueError) as e:
                raise ValueError(f"Dato incompleto o inválido en la fila {i}.") from e
            if not np.isfinite([x, y, z]).all():
                raise ValueError(f"Revise los valores numéricos de la fila {i}.")
            if column == "ph" and not 0 <= z <= 14:
                raise ValueError(f"El pH de la fila {i} está fuera del intervalo admitido de 0 a 14.")
            if uid in ids or not uid:
                raise ValueError(f"ID repetido o vacío en la fila {i}.")
            ids.add(uid)
            c = int(np.floor((x-frame.x)/frame.rx))
            r = int(np.floor((frame.y-y)/frame.ry))
            if frame.at(r, c) < 0:
                raise ValueError(f"Fila {i} fuera de la máscara. Verifique el SRC y el área de estudio.")
            points.append((x, y))
            values.append(z)
    if len(points) < 2:
        raise ValueError("Incluya al menos dos sitios con mediciones.")
    return np.asarray(points), np.asarray(values)


def _inside_hull(xy, grid):
    """Envolvente convexa de Andrew, incluye el borde. No requiere SciPy."""
    def cross(a, b, c):
        return (b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0])

    def chain(points):
        out = []
        for p in points:
            while len(out) >= 2 and cross(out[-2], out[-1], p) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]

    pts = sorted(map(tuple, xy))
    hull = chain(pts)+chain(reversed(pts))
    if len(hull) < 3:
        raise ValueError("Los sitios no delimitan una superficie de predicción.")
    mask = np.ones(len(grid), dtype=bool)
    for a, b in zip(hull, hull[1:]+hull[:1]):
        mask &= cross(a, b, grid.T) >= 0
    return mask


def _domain(frame, xy, reach):
    """La grilla cubre el rectángulo de la imagen. Cada centro se verifica en la rejilla nativa."""
    width, height = frame.w*frame.rx, frame.h*frame.ry
    # Resolución de visualización limitada, independiente del tamaño del píxel del dron.
    step = max(width, height)/180.
    nx = min(frame.w, max(1, round(width/step)))
    ny = min(frame.h, max(1, round(height/step)))
    dx, dy = width/nx, height/ny
    xx = frame.x + (np.arange(nx)+.5)*dx
    yy = frame.y - (np.arange(ny)+.5)*dy
    grid = np.column_stack((np.tile(xx, ny), np.repeat(yy, nx)))
    keep = _inside_hull(xy, grid)
    # No extrapolar a huecos grandes sin sitios vecinos dentro del alcance.
    batch = max(1, 500_000 // len(xy))
    for start in range(0, len(grid), batch):
        section = slice(start, start+batch)
        keep[section] &= _distance(grid[section], xy).min(axis=1) <= reach
    # Orden por bloque para evitar lecturas repetidas de archivos grandes.
    idx = np.flatnonzero(keep)
    col = np.floor((grid[idx, 0]-frame.x)/frame.rx).astype(np.int64)
    row = np.floor((frame.y-grid[idx, 1])/frame.ry).astype(np.int64)
    for k in np.lexsort((col//128, row//128)):
        keep[idx[k]] = frame.at(int(row[k]), int(col[k])) >= 0
    if not np.any(keep):
        raise ValueError("Ningún centro de celda reúne las condiciones de soporte espacial.")
    return (frame.x, dx, 0., frame.y, 0., -dy), keep.reshape(ny, nx), grid[keep]


def _make_map(soil, frame, path, notify):
    """GeoTIFF de dos bandas con predicción puntual y su error estándar condicional."""
    from osgeo import gdal

    model = soil["fit"]["selected"]
    gt, keep, grid = _domain(frame, soil["xy"], model["range"])
    notify(84, "Calculando predicciones y errores estándar en el área con soporte")
    pred, se = predict_ok(soil["xy"], soil["z"], model, grid)
    if not np.isfinite(pred).all() or not np.isfinite(se).all():
        raise ValueError("La predicción produjo valores no finitos.")
    if soil["variable"].casefold() == "ph" and ((pred < 0) | (pred > 14)).any():
        raise ValueError("Hay predicciones de pH fuera del intervalo de 0 a 14. Revise el modelo.")
    ny, nx = keep.shape
    image = np.full((2, ny, nx), np.nan, dtype=float)
    image[0][keep], image[1][keep] = pred, se
    metadata = dict(variable=soil["variable"], unit=soil["unit"], model=model["name"],
                    nugget=model["nugget"], sill=model["sill"], range_m=model["range"],
                    cv_rmse=model["cv_rmse"], baseline_rmse=soil["fit"]["baseline_rmse"],
                    sites=len(soil["z"]), cells=int(keep.sum()), width=nx, height=ny,
                    cell_x_m=gt[1], cell_y_m=-gt[5],
                    support="Centros válidos en envolvente convexa a distancia <= alcance de un sitio")
    ds = gdal.GetDriverByName("GTiff").Create(str(path), nx, ny, 2, gdal.GDT_Float64,
                                             options=["COMPRESS=DEFLATE", "PREDICTOR=3"])
    if ds is None:
        raise OSError("No se pudo crear el GeoTIFF de suelos.")
    try:
        if ds.SetGeoTransform(gt) != 0 or ds.SetProjection(frame.wkt) != 0:
            raise OSError("No se pudo asignar la georreferenciación del mapa de suelos.")
        ds.SetMetadata({k: str(v) for k, v in metadata.items()})
        if soil.get("demo"):
            ds.SetMetadataItem("GSL_DEMO", "YES")
        for i, label in enumerate(("Predicción", "Error estándar"), 1):
            band = ds.GetRasterBand(i)
            band.SetDescription(f"{label} · {soil['variable']}")
            if soil["unit"]:
                band.SetUnitType(soil["unit"])
            if band.SetNoDataValue(float("nan")) != 0 or band.WriteArray(image[i-1]) != 0:
                raise OSError("Error al escribir las bandas de kriging.")
            band = None
        if ds.FlushCache() not in (None, 0):
            raise OSError("Error al finalizar el GeoTIFF de suelos.")
    finally:
        ds = None
    # Se conserva la miniatura en memoria para regenerar el PDF sin reabrir la fuente.
    soil.update(map=str(path), grid=metadata, _surfaces=image)


def fielddata(cfg, folder=None, notify=lambda p, m: None):
    """Analizar una variable medida y producir el mapa solicitado si el ajuste lo admite."""
    from pathlib import Path
    from .sampling import _Population

    variable = (cfg.get("soil_variable") or "").strip() or "ph"
    unit = (cfg.get("soil_unit") or "").strip()
    if variable.casefold() == "ph":
        variable, unit = "pH", ""
    if not variable.isprintable() or (unit and not unit.isprintable()):
        raise ValueError("Revise los caracteres de la variable o unidad.")
    strata = cfg.get("strata_path") if (cfg.get("method") or "").startswith("strat") else None
    frame = _Population(cfg["input"], cfg["bands"], strata)
    xy, z = _read_sites(Path(cfg["soil_file"]), frame, variable)
    with np.errstate(invalid="raise", over="raise"):
        fit = fit_soil(xy, z)
    demo = (Path(cfg["soil_file"]).name.casefold().startswith("ph_demo_")
            or frame.raster.ds.GetMetadataItem("GSL_DEMO") == "YES")
    soil = dict(xy=xy, z=z, fit=fit, variable=variable, unit=unit, demo=demo)
    if cfg.get("soil_map"):
        if not fit["selected"]:
            soil["map_warning"] = "Sin mapa de kriging. No se identificó un modelo admisible."
        elif fit["selected"]["fold_warnings"]:
            soil["map_warning"] = "Sin mapa de kriging por inestabilidad en una partición espacial."
        elif folder is None:
            soil["map_warning"] = "Falta la carpeta de salida del mapa de kriging."
        else:
            notify(81, "Delimitando el área de predicción de suelos")
            try:
                _make_map(soil, frame, Path(folder)/"Kriging_M2.tif", notify)
            except InterruptedError:
                raise
            except (ValueError, OSError, RuntimeError, np.linalg.LinAlgError, ArithmeticError) as e:
                soil["map_warning"] = f"Se omitió el mapa de kriging. {e}"
        if soil.get("map_warning"):
            fit["warnings"].insert(0, soil["map_warning"])
    return soil
