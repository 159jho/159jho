"""Apéndice opcional. Mediciones externas, separadas del plan de muestreo."""
# SPDX-License-Identifier: GPL-3.0-or-later
import numpy as np
from matplotlib.ticker import MaxNLocator, FuncFormatter

from .reports import (page, heading, drawmap, box, chart, paragraph, table, metrics,
                      note, line, txt, spatialtext, num, families, ink, muted, teal,
                      blue, gold, H, W, Line2D, page_y)
from .soil import curve


def _fmt(value, digits=3):
    if value is None:
        return "—"
    if abs(value) >= 10000 or 0 < abs(value) < 10**(1-digits):
        return f"{value:.2e}".replace(".", ",")
    return num(value, digits)


def _label(soil):
    def brief(text, length):
        return text if len(text) <= length else text[:length-1]+"…"
    col = brief(soil.get("variable", "pH"), 40)
    unit = brief(soil.get("unit", ""), 18)
    return col + (f" ({unit})" if unit else "")


def _observations(f, geo, xy, z):
    """Mostrar las localizaciones de la tabla cargada, sin interpolar."""
    heading(f, 34, 132, "A", "Mediciones por sitio")
    artist = drawmap(f, (68, 159, 206, 147), geo, small=True, values=(xy, z))
    if np.ptp(z) > 0:
        cax = box(f, 78, 330, 184, 7)
        cb = f.colorbar(artist, cax=cax, orientation="horizontal")
        cb.set_ticks(np.linspace(z.min(), z.max(), 4))
        cb.ax.xaxis.set_major_formatter(FuncFormatter(lambda x, _: _fmt(x, 2)))
        cb.outline.set_visible(False)
        cb.ax.tick_params(labelsize=7, colors=muted, length=2, pad=2)
    else:
        tag = "Valor observado de " if len(z) == 1 else "Valor constante de "
        txt(f, 169, 329, tag + _fmt(z[0]), 8.4, c=muted, ha="center")
    if len(z) > 1:
        txt(f, 170, 359, f"Mediana   {_fmt(np.median(z), 2)}", 8.2, True, c=ink, ha="center")
    spatialtext(f, geo, 386)


def _semivariogram(f, d, model):
    heading(f, 292, 132, "B", "Semivariograma y pares por intervalo")
    if not d["pairs"]:
        paragraph(f, 306, 198, "Sin pares dentro del límite de distancia. "
                  "Se requieren más sitios para estimar la semivarianza.", 43)
        return
    cutoff = d["cutoff"]
    x = np.asarray(d["distance"])
    a = box(f, 337, 162, 217, 121)
    chart(a)
    a.set_xlim(0, cutoff)
    upper = max(max(d["gamma"]), model["sill"] if model else 0.)
    a.set_ylim(0, upper*1.12 if upper > 0 else 1.)
    a.set_ylabel("Semivarianza (u²)", fontsize=8.2, color=ink)
    a.tick_params(bottom=False, labelbottom=False)
    if model:
        h = np.linspace(cutoff*1e-8, cutoff, 401)
        a.plot(h, curve(h, model), c=teal, lw=1.6, zorder=3)
        a.axhline(model["sill"], color=gold, lw=1, ls="--")
        a.axhline(model["nugget"], color=muted, lw=1, ls=":", zorder=3)
        a.axvline(model["range"], color=blue, lw=1, ls="-.")
        a.scatter(0., model["nugget"], color=muted, s=19, clip_on=False, zorder=4)
    a.scatter(x, d["gamma"], s=22, color=ink, edgecolor="white", lw=.5, zorder=5, clip_on=False)
    b = box(f, 337, 302, 217, 40)
    chart(b)
    b.set_xlim(0, cutoff)
    b.set_ylim(0, max(d["pairs"])*1.30)
    b.yaxis.set_major_locator(MaxNLocator(nbins=2, integer=True, prune="upper"))
    b.xaxis.set_major_locator(MaxNLocator(nbins=5))
    b.xaxis.set_major_formatter(FuncFormatter(lambda t, _: f"{t:.4g}".replace(".", ",")))
    b.set_xlabel("Distancia entre sitios (m)", fontsize=8.2, color=ink, labelpad=3)
    b.set_ylabel("Pares", fontsize=8.2, color=ink)
    counts = np.zeros(12, dtype=int)
    counts[np.asarray(d["bin_id"])-1] = d["pairs"]
    centers = (np.arange(12)+.5)*d["bin_width"]
    b.bar(centers, counts, width=d["bin_width"]*.83, color="#91bebd")
    for t, n in zip(centers, counts):
        b.annotate(str(n), (t, n), xytext=(0, 1), textcoords="offset points",
                   ha="center", va="bottom", fontsize=6.5 if counts.max() < 10000 else 5.8, color=ink)


def _fitted(f, d, m):
    fam = families[m["name"]]
    digits = 4 if m["sill"] < .01 else 3
    for x, label, val, c in (
        (34, "Pepita (u²)", _fmt(m["nugget"], digits), muted),
        (164, "Componente espacial (u²)", _fmt(m["partial_sill"], digits), teal),
        (320, "Meseta total (u²)", _fmt(m["sill"], digits), gold),
        (458, "Alcance (m)" if m["range_type"] == "exact" else "Alcance al 95 % (m)",
         num(m["range"], 1), blue)):
        # El trazo y el color corresponden a la curva y a las líneas auxiliares.
        ls = {muted: ":", teal: "-", blue: "-.", gold: "--"}[c]
        f.add_artist(Line2D([x/W, (x+14)/W], [1-page_y(f,424.5)/H]*2, transform=f.transFigure,
                            color=c, ls=ls, lw=1.4))
        txt(f, x+18, 419, label, 8.6, True, c)
        txt(f, x, 431, val, 14, True)
    exact = m["range_type"] == "exact"
    definition = ("El alcance corresponde a la meseta." if exact else
                  "El alcance representa el 95 % de la contribución espacial.")
    paragraph(f, 34, 457, f"Modelo {fam}. La meseta suma la pepita y el componente espacial. u² expresa la unidad al cuadrado. "
              + definition, 115, 8.4, 11, muted)
    heading(f, 34, 493, "C", "Validación cruzada del kriging ordinario en cuatro cuadrantes")
    rows = []
    for v in d["models"]:
        state = ("Elegido" if v["name"] == m["name"] else
                 "Admisible" if v["stable"] else "Inestable")
        rows.append([families[v["name"]].capitalize(), state,
                     _fmt(v["cv_me"], 4), _fmt(v["cv_mae"], 4), _fmt(v["cv_rmse"], 4)])
    table(f, 516, ["Modelo", "Ajuste global", "Sesgo", "MAE", "RMSE"], rows,
          [34, 241, 349, 456, 560], 18, 8.7)
    paragraph(f, 34, 599, "Cada ajuste excluye el cuadrante evaluado. El sesgo es la media de la predicción menos el valor observado. "
              "MAE y RMSE indican el error absoluto medio y la raíz del error cuadrático medio, en la unidad de medida original.",
              115, 8.7, 11, muted)
    baseline = d["baseline_rmse"]
    delta = 100*(1-m["cv_rmse"]/baseline)
    text = (f"El modelo {fam} redujo el RMSE un {num(delta, 2)} % frente a la media de entrenamiento "
            f"({_fmt(baseline, 4)}). ")
    if d.get("warnings"):
        text += d["warnings"][0] + " "
    elif m["nugget"] == 0:
        text += "La pepita llegó al límite inferior del ajuste. Aun así, puede existir error de medición. "
    else:
        text += (f"La pepita equivale al {num(100*m['nugget']/m['sill'])} % de la meseta. "
                 "Puede reflejar error de medición o variación a distancias muy cortas. ")
    return text + "La comparación es interna. Revise la tendencia y la anisotropía antes de usar el ajuste."


def _diagnostic(f, d, z):
    heading(f, 34, 426, "C", "Información disponible para el ajuste")
    nbin = len(d["pairs"])
    first = d["pairs"][0] if nbin and d["bin_id"][0] == 1 else 0
    values = ((34, "Pares posibles", num(d["all_pairs"], 0)),
              (168, "Pares incluidos", num(d["used_pairs"], 0)),
              (301, "Intervalos ocupados", f"{nbin} / 12" if d["cutoff"] else "—"),
              (449, "Pares del primer intervalo", str(first) if d["cutoff"] else "—"))
    for x, tag, v in values:
        metrics(f, x, 453, [(tag, v)])
    line(f, 34, 496, 561, 496)
    txt(f, 34, 511, "Sin modelo seleccionado", 10, True, gold)
    cause = (d.get("warnings") or ["Los datos requieren una revisión adicional."])[-1]
    paragraph(f, 34, 529, cause, 104, 9.5, 13)
    if d["cutoff"]:
        msg = (f"El primer intervalo abarca distancias menores de {num(d['bin_width'])} m. "
               "Los pares comparten sitios y no constituyen observaciones independientes.")
    else:
        msg = "Sin pares de ubicaciones distintas, no hay semivariograma experimental."
    paragraph(f, 34, 590, msg, 108, 9.1, 12, muted)
    if len(z) == 1:
        return ("Una sola medición describe la variable en su punto de origen. Para estudiar la variación espacial "
                "se necesitan observaciones adicionales a diferentes distancias y con el mismo protocolo.")
    if np.ptp(z) == 0:
        return ("Los valores coinciden en todos los sitios. Revise la precisión y el redondeo de la medición. "
                "Una serie constante no permite identificar el alcance espacial.")
    if d["status"] == "unresolved":
        return ("No se justifica informar la pepita, la meseta y el alcance como parámetros validados. "
                "Explore otros intervalos y direcciones. El mapa conserva únicamente los valores observados.")
    return ("Los pares cercanos ayudan a estimar la pepita. Para distinguir la meseta y el alcance también "
            "se necesitan pares a distancias intermedias y largas. Los datos disponibles solo permiten "
            "describir los valores observados y su distribución espacial.")


def soil_pages(pdf, r, g, page_no):
    """Informar el ajuste y, cuando procede, el par de mapas de kriging."""
    if not r.get("soil"):
        return 0
    s = r["soil"]
    xy = np.asarray(s["xy"], float)
    z = np.asarray(s["z"], float)
    if not len(z):
        return 0
    d = s["fit"]
    model = d["selected"]
    observations = "1 sitio" if len(z) == 1 else f"{len(z)} sitios"
    f = page("02  /  SUELOS", "Variación espacial del suelo",
             f"{_label(s)}   •   {observations} con mediciones del CSV. Estos sitios se analizan "
             "por separado de los puntos propuestos en el plan de muestreo.", g, page_no)
    _observations(f, g, xy, z)
    _semivariogram(f, d, model)
    line(f, 34, 407, 561, 407)
    text = _fitted(f, d, model) if model else _diagnostic(f, d, z)
    method = (f"Se usaron {num(d['used_pairs'], 0)} de {num(d['all_pairs'], 0)} pares hasta "
              f"{num(d['cutoff'])} m en 12 intervalos. Los puntos oscuros representan la semivarianza media de cada intervalo."
              if d["used_pairs"] else "")
    if method:
        paragraph(f, 34, 642, method, 117, 8.7, 11, muted)
    note(f, text, "Semivariograma omnidireccional de Matheron. Ajuste ponderado por el número de pares cuando procede. "
         "Consulte las recomendaciones de muestreo de Webster y Oliver (1992) "
         "y Lark y Marchant (2018).", y=678)
    pdf.savefig(f, dpi=300)
    if s.get("map") and "_surfaces" in s:
        _map_page(pdf, s, g, page_no+1)
        return 2
    return 1


def _map_page(pdf, soil, geo, page_no):
    """Comparación de la predicción puntual y su error estándar condicional."""
    info = soil["grid"]
    f = page("02  /  SUELOS", "Kriging ordinario del suelo",
             f"{_label(soil)}   •   {info['sites']} mediciones. Modelo {families[info['model']]} "
             "con media constante e isotropía. El color representa el valor en el centro de cada celda.",
             geo, page_no)
    for j, (arr, title, cmap) in enumerate(zip(soil["_surfaces"],
            ("Predicción puntual", "Error estándar del modelo"), ("viridis", "magma"))):
        left = 34 + 268*j
        heading(f, left, 134, "AB"[j], title)
        m = drawmap(f, (left+35, 161, 217, 188), geo, continuous=arr, cmap=cmap, small=True)
        a = m.axes
        # Las ubicaciones se superponen sin cambiar la escala cromática del mapa.
        a.scatter(*soil["xy"].T, s=max(2, min(8, 700/info["sites"])),
                  edgecolors=ink, linewidths=.3, color="white", zorder=4)
        cb = f.colorbar(m, cax=box(f, left+41, 376, 202, 8), orientation="horizontal")
        valid = arr[np.isfinite(arr)]
        lo, hi = valid.min(), valid.max()
        cb.set_ticks(np.linspace(lo, hi, 4) if hi > lo else [lo])
        cb.ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _: _fmt(v, 3)))
        cb.outline.set_visible(False)
        cb.ax.tick_params(labelsize=7, colors=muted, length=2, pad=2)
    txt(f, 34, 416, "Este y norte de cuadrícula (m)   •   "+geo["crs"], 8, c=muted)
    txt(f, 34, 430, "Los círculos indican sitios medidos. El fondo blanco queda fuera del dominio de predicción.", 8, c=muted)
    line(f, 34, 452, 561, 452)
    heading(f, 34, 470, "C", "Dominio y resolución de la predicción")
    metrics(f, 34, 500, [("Centros estimados", num(info["cells"], 0))])
    metrics(f, 173, 500, [("Columnas × filas", f"{info['width']} × {info['height']}")])
    metrics(f, 304, 500, [("Celda en metros", f"{_fmt(info['cell_x_m'], 2)} × {_fmt(info['cell_y_m'], 2)}")])
    metrics(f, 472, 500, [("Alcance (m)", _fmt(info["range_m"], 2))])
    paragraph(f, 34, 546, "Se calcula una predicción por centro de celda dentro de la máscara válida y de la "
              "envolvente convexa de las observaciones. La distancia al sitio más cercano debe ser menor o igual "
              "al alcance del modelo. Las exclusiones limitan las predicciones y no se modelan como barreras.",
              109, 9.3, 12.6)
    paragraph(f, 34, 603, "El GeoTIFF contiene la predicción en la banda 1 y el error estándar en la banda 2. "
              "La resolución de esta malla sirve para visualizar el ajuste. La distancia entre mediciones "
              "condiciona el detalle que puede interpretarse.", 110, 9.3, 12.6, muted)
    delta = 100*(1-info["cv_rmse"]/info["baseline_rmse"])
    note(f, f"El RMSE disminuyó un {num(delta, 2)} % frente a la media de entrenamiento en cuatro cuadrantes. "
         "Esta comparación interna sirve para elegir el modelo. Verifique si la mejora justifica su uso y evalúe "
         "el mapa con observaciones independientes. El error estándar depende del modelo y excluye la incertidumbre "
         "en la estimación de sus parámetros.",
         "Las dos escalas de color son independientes. Un valor bajo del error estándar indica menor incertidumbre "
         "condicional, sin garantizar la exactitud local.", y=678)
    pdf.savefig(f, dpi=300)
