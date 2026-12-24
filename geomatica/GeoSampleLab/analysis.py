"""Ejecuciones aisladas. El llamador es dueño de la carpeta temporal."""
from pathlib import Path
from .engine import run
from .sampling import sample, subpoints
from .soil import fielddata
from .preprocess import prepare

def execute(config,folder,notify=lambda p,m:None):
    tmp=Path(folder)
    tmp.mkdir(parents=True, exist_ok=True)
    opts=dict(config)
    opts.setdefault('auto_zero',True)
    if opts['module']==1:
        opts.setdefault('k',4)
        opts.setdefault('smooth',False)
        opts.setdefault('indices',[])
        opts.setdefault('value_kind','digital')
        opts.setdefault('kmax',7)
        opts.setdefault('train_pixels',25000)
    if not opts.get('signature'):
        source=Path(opts['input'])
        st=source.stat()
        opts['signature']=(str(source.resolve()),st.st_size,st.st_mtime_ns)
    cfg=prepare(opts,tmp,lambda p,m:notify(.1*p if p is not None else None,m))
    report_progress=notify
    def notify(p,m):
        report_progress(10+.9*p if p is not None else None,m)
    if cfg['module']==1:
        cfg['output']=str(tmp/'work')
        r=run(cfg,lambda p,m:notify(.86*p if p is not None else None,m))
    else:
        if cfg.get('depth_to') is not None and cfg['depth_to']<=cfg['depth_from']:
            raise ValueError('La profundidad final debe ser mayor que la inicial.')
        options=['random','systematic','stratified','strat_systematic'] if cfg.get('compare') else [cfg['method']]
        if not cfg.get('strata_path'):options=[m for m in options if not m.startswith('strat')]
        if cfg['method'] not in options: raise ValueError('Para estratificar seleccione un mapa de estratos o ejecute primero M1.')
        designs=[]
        for j,method in enumerate(options):
            dist=0 if 'systematic' in method else cfg['min_distance']
            v=sample(cfg['input'],cfg['bands'],method,cfg['points'],cfg['seed'],cfg['allocation'],dist,cfg['block'],cfg.get('strata_path'),lambda p,m:notify((j+p/100)*67/len(options),m))
            v.update(method=method,cfg=cfg);designs.append(v)
        r=dict(next(v for v in designs if v['method']==cfg['method']))
        if len(options)>1:r['comparison']=designs
        notify(70,'Preparando las unidades de campo')
        if cfg.get('per_site',1)>1:
            sub,notes=subpoints(cfg['input'],cfg['bands'],r['points'],cfg['seed']+1000,cfg['radius'],cfg['per_site'],cfg.get('strata_path'))
            r['subpoints']=sub;r['warnings'].extend(notes)
        for p in r.get('subpoints',r['points']):
            if cfg.get('depth_to') is not None:p.update(depth_from=cfg['depth_from'],depth_to=cfg['depth_to'])
            p['method']=cfg['method']
        if cfg.get('soil_file'):
            notify(79,'Analizando las mediciones del CSV')
            try:
                soil=fielddata(cfg,tmp,notify)
                r['soil']=soil
                r['warnings'].extend(soil['fit']['warnings'])
                if Path(cfg['soil_file']).name.lower().startswith('ph_demo_'):r['demo']=True
            except InterruptedError:
                raise
            except Exception as exc:
                r.pop('soil',None)
                msg='No se pudo leer el archivo CSV.' if isinstance(exc,OSError) else str(exc)
                r['soil_error']='Anexo omitido. '+msg
                r['warnings'].insert(0,r['soil_error'])
    r['warnings'].extend(cfg.get('preparation',{}).get('warnings',[]))
    r.update(module=cfg['module'],cfg=cfg,pdf=str(tmp/'informe.pdf'))
    notify(88,'Componiendo el informe PDF')
    from .reports import build_pdf
    try:
        build_pdf(r,r['pdf'])
    except InterruptedError:
        raise
    except Exception as exc:
        if 'soil' not in r:
            raise
        del r['soil']
        r['soil_error']='Anexo omitido por un error al dibujarlo. '+str(exc)
        r['warnings'].insert(0,r['soil_error'])
        for img in tmp.glob('vista_*.png'):
            img.unlink()
        build_pdf(r,r['pdf'])
    notify(100,'Listo para revisar')
    return r
