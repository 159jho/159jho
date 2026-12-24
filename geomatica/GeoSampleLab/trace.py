# SPDX-License-Identifier: GPL-3.0-or-later
"""Documentación exportable del cálculo, sin copiar datos ni rutas personales."""
import csv
import json
import math
from pathlib import Path
import numpy as np
from osgeo import gdal
from .common import VERSION, color

def plain(value):
    if isinstance(value, (np.generic,np.ndarray)):
        return plain(value.tolist())
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {str(k):plain(v) for k,v in value.items()}
    if isinstance(value, (tuple,list)):
        return [plain(v) for v in value]
    return value

def _name(value):
    return Path(str(value).replace('\\','/')).name if value else None

def summary(r):
    cfg = r['cfg']
    settings = {key:cfg[key] for key in (
        'module','seed','block','points','allocation','min_distance','k','kmax','train_pixels',
        'smooth','value_kind','indices','auto_zero','manual_nodata','method','compare','per_site',
        'radius','depth_from','depth_to','soil_variable','soil_unit','soil_map','sample_size'
    ) if key in cfg}
    settings['input'] = _name(cfg.get('source_input',cfg['input']))
    for key in ('dem','aoi','exclude','strata_path','soil_file'):
        if cfg.get(key):
            settings[key] = _name(cfg[key])
    settings['bands'] = cfg.get('source_bands',cfg['bands'])
    settings['roles'] = cfg.get('source_roles',cfg.get('roles'))
    rows = [dict(s,weight=s['area_ha']/sum(t['area_ha'] for t in r['stats']),
                 color=color(s['cluster_id'])) for s in r['stats']]
    doc = dict(schema='GeoSampleLab/1',version=VERSION, gdal=gdal.VersionInfo('RELEASE_NAME'),
               numpy=np.__version__, parameters=settings, preparation=cfg.get('preparation',{}),
               crs_wkt=r['wkt'], strata=rows, sites=len(r['points']),
               takes=len(r.get('subpoints') or r['points']),warnings=r['warnings'],
               simulated=bool(r.get('demo') or r.get('_report_map',{}).get('demo')))
    if cfg.get('signature'):
        doc['source_size_bytes'],doc['source_mtime_ns'] = cfg['signature'][1:]
    for key in ('k','model','scores','representativeness','profiles','spacing'):
        if key in r:doc[key]=r[key]
    if 'features' in r:
        doc['features']={f'f{i:02d}':v for i,v in enumerate(r['features'],1)}
        doc['centroid_units']='z = (x - mean) / scale. Column order matches features.'
        doc['input_bands']=r.get('metadata',{}).get('bands',[])
    if cfg.get('m1_summary'):
        doc['linked_m1']=cfg['m1_summary']
        doc['parameters']['strata_path']='linked_m1'
    total=cfg.get('preparation',{}).get('total_pixels')
    if total:
        count=sum(s['pixels'] for s in rows)
        doc['eligible_pixels']=count
        doc['excluded_pct']=100*(total-count)/total
    if r.get('comparison'):
        doc['comparison']=[dict(method=v['method'],strata=v['stats'],sites=len(v['points']),
                                warnings=v.get('warnings',[])) for v in r['comparison']]
    if r.get('soil'):
        soil=r['soil']
        doc['soil']={'variable':soil.get('variable'),'unit':soil.get('unit'),
                     'sites':len(soil['z']),'map_available':bool(soil.get('map')),
                     'grid':soil.get('grid'),
                     'fit':{k:v for k,v in soil['fit'].items() if k in
                            ('warnings','status','baseline_rmse','pairs','distance','gamma','cutoff','bin_width')}}
        model=soil['fit'].get('selected')
        if model:
            doc['soil']['fit']['selected']={k:v for k,v in model.items() if k!='cv_predictions'}
    return plain(doc)

def write_trace(folder,r):
    doc=summary(r)
    path=Path(folder)/('Parametros_M%d.json'%r['module'])
    table=Path(folder)/('Estratos_M%d.csv'%r['module'])
    with path.open('x',encoding='utf-8') as f:
        json.dump(doc,f,ensure_ascii=False,allow_nan=False,indent=2)
    with table.open('x',newline='',encoding='utf-8-sig') as f:
        writer=csv.DictWriter(f,fieldnames=list(doc['strata'][0]))
        writer.writeheader()
        writer.writerows(doc['strata'])
    return path,table
