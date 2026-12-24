# SPDX-License-Identifier: GPL-3.0-or-later
"""Constantes compartidas por la interfaz, las salidas y los informes."""
import colorsys
from configparser import ConfigParser
from pathlib import Path
from math import ceil
from statistics import NormalDist

_meta = ConfigParser(interpolation=None)
_meta.read(str(Path(__file__).with_name('metadata.txt')), encoding='utf-8')
VERSION = _meta.get('general', 'version')
METHOD = {'random':'Aleatorio simple', 'stratified':'Aleatorio estratificado',
          'systematic':'Sistemático', 'strat_systematic':'Sistemático por estrato'}
ROLE = {'Other':'Otra','Blue':'Azul','Green':'Verde','Red':'Rojo','Red Edge':'Borde rojo',
        'NIR':'NIR','SWIR':'SWIR','Panchromatic':'Pancromática','Thermal':'Térmica','Exclude':'Excluir'}
PALETTE = ('#12354A','#21669A','#17897C','#D9A443','#AB647B','#76B6D1','#788947',
           '#615799','#BF603E','#6B8C94','#856D53','#7A9AD1','#776072')

def color(j):
    j = int(j)
    if 0 <= j < len(PALETTE):
        return PALETTE[j]
    rgb = colorsys.hls_to_rgb((j * .61803398875) % 1, .40 + (j%3)*.08, .64)
    return '#' + ''.join('%02X' % round(255 * c) for c in rgb)

def sample_size(confidence=.95, proportion=.5, margin=.05, population=0):
    """Aproximación normal bilateral para una proporción bajo MAS sin reemplazo."""
    if not (0 < confidence < 1 and 0 < proportion < 1 and 0 < margin < 1
            and int(population) == population and population >= 0):
        raise ValueError('Revise la confianza, proporción, margen y población.')
    z = NormalDist().inv_cdf(.5 + confidence/2)
    n = z*z * proportion*(1-proportion)/margin**2
    return max(1, ceil(n/(1+(n-1)/population) if population else n))
