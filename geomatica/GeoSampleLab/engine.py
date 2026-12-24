# SPDX-License-Identifier: GPL-3.0-or-later
"""Bounded-memory spectral clustering and candidate sample design. No QGIS imports."""
import math, time
from pathlib import Path
import numpy as np
from .raster import Raster, LabelWriter, windows

from .sampling import _quota, Separation


def available_indices(roles):
    present=set(roles); requirements={'NDVI':{'NIR','Red'},'NDRE':{'NIR','Red Edge'},'GNDVI':{'NIR','Green'},'NDWI':{'Green','NIR'},'NGRDI':{'Green','Red'},'VARI':{'Green','Red','Blue'},'ExG':{'Green','Red','Blue'}}
    return [name for name,required in requirements.items() if required<=present]

def features(arr,roles,indices):
    d={r:arr[...,j] for j,r in enumerate(roles) if r!='Other'}
    def div(a,b):
        return np.divide(a,b,out=np.full_like(a,np.nan),where=np.abs(b)>1e-10)
    extras=[]
    for name in indices:
        if name=='NDVI': a,b=d['NIR'],d['Red']; v=div(a-b,a+b)
        elif name=='NDRE': a,b=d['NIR'],d['Red Edge']; v=div(a-b,a+b)
        elif name=='GNDVI': a,b=d['NIR'],d['Green']; v=div(a-b,a+b)
        elif name=='NDWI': a,b=d['Green'],d['NIR']; v=div(a-b,a+b)
        elif name=='NGRDI': a,b=d['Green'],d['Red']; v=div(a-b,a+b)
        elif name=='VARI': a,b,c=d['Green'],d['Red'],d['Blue']; v=div(a-b,a+b-c)
        elif name=='ExG': a,b,c=d['Green'],d['Red'],d['Blue']; v=div(2*a-b-c,a+b+c)
        else: raise ValueError('Índice desconocido: '+name)
        extras.append(v)
    return np.concatenate([arr,np.stack(extras,axis=-1)],axis=-1) if extras else arr

def _sum3(a, dtype):
    # Ventana separable sin reflexión ni repetición en los bordes externos.
    h = a.astype(dtype, copy=True)
    h[:, :-1] += a[:, 1:]
    h[:, 1:] += a[:, :-1]
    z = h.copy()
    z[:-1, :] += h[1:, :]
    z[1:, :] += h[:-1, :]
    return z


def read_features(r, inds, roles, idx, w, smooth=False):
    """Filtra bandas en la rejilla de entrada, preservando los centros excluidos.

    La lectura incluye un halo de un píxel. El divisor de cada media es la
    cantidad de vecinos válidos (incluido el propio centro) incluso en bordes.
    Los índices, si se han solicitado, se calculan tras el suavizado.
    """
    if smooth:
        x, y, nx, ny = w
        x0, y0 = max(0, x-1), max(0, y-1)
        x1, y1 = min(r.width, x+nx+1), min(r.height, y+ny+1)
        a, valid = r.read(inds, (x0, y0, x1-x0, y1-y0))
        # Raster.read devuelve cero en celdas inválidas, por lo que no suman.
        denom = np.maximum(1, _sum3(valid, np.uint8))
        for j in range(len(inds)):
            total = _sum3(a[..., j], np.float64)
            np.divide(total, denom, out=a[..., j])
        region = np.s_[y-y0:y-y0+ny, x-x0:x-x0+nx]
        a, valid = a[region], valid[region]
        a[~valid] = 0.
    else:
        a, valid = r.read(inds, w)
    with np.errstate(over='ignore', invalid='ignore'):
        f = features(a, roles, idx)
    valid &= np.isfinite(f).all(axis=-1)
    return f, valid


def _priorities(valid, w, width, salt):
    """Permutación de 64 bits (mezcla SplitMix64) sobre el índice de celda.

    Las dos reservas reciben semillas independientes. El orden de visita y
    el tamaño de bloque no alteran el conjunto ni el orden de la muestra.
    """
    x, y, nx, ny = w
    ix = np.flatnonzero(valid).astype(np.uint64)
    ix += (ix // np.uint64(nx)) * np.uint64(width-nx)
    ix += np.uint64(y*width+x)
    ix += salt
    ix ^= ix >> 30
    ix *= np.uint64(0xbf58476d1ce4e5b9)
    ix ^= ix >> 27
    ix *= np.uint64(0x94d049bb133111eb)
    return ix ^ (ix >> 31)


def pool_add(old, vals, keys, cap):
    if old is not None:
        keys=np.concatenate([old[0],keys]); vals=np.concatenate([old[1],vals])
    if len(keys)>cap:
        ix=np.argpartition(keys,cap-1)[:cap]; keys,vals=keys[ix],vals[ix]
    return keys,vals

def d2(x,c):
    # bounded caller sizes; avoid large BLAS thread pools on small feature dimensions
    return np.maximum(0.,((x[:,None,:]-c[None,:,:])**2).sum(axis=2))

def predict(x,c):
    out=np.empty(len(x),np.int32); distances=np.empty(len(x),np.float32)
    # Bound temporary array to ~16 MiB irrespective of K/feature count.
    chunk=max(1,min(16384,4000000//max(1,c.shape[0]*c.shape[1])))
    for start in range(0,len(x),chunk):
        m=d2(x[start:start+chunk],c); labels=m.argmin(axis=1); out[start:start+len(m)]=labels; distances[start:start+len(m)]=m[np.arange(len(m)),labels]
    return out,distances

def fit_minibatch(x,k,seed,batch=2048,steps=100):
    """NumPy mini-batch k-means with k-means++ seeding and cumulative means."""
    rng=np.random.default_rng(seed); c=[x[rng.integers(len(x))].copy()]; nearest=((x-c[0])**2).sum(axis=1)
    for _ in range(1,k):
        total=nearest.sum(dtype=np.float64)
        if total<=0: raise ValueError('K excede los valores espectrales distintos en la muestra.')
        j=rng.choice(len(x),p=nearest.astype(float)/total); c.append(x[j].copy()); nearest=np.minimum(nearest,((x-c[-1])**2).sum(axis=1))
    c=np.array(c,dtype=np.float32); counts=np.zeros(k,dtype=np.int64)
    for _ in range(steps):
        b=x[rng.choice(len(x),min(batch,len(x)),replace=False)]; lab,_=predict(b,c)
        for j in range(k):
            vals=b[lab==j]; n=len(vals)
            if n:
                c[j]=(c[j]*counts[j]+vals.sum(axis=0,dtype=np.float64))/(counts[j]+n); counts[j]+=n
    return c

def silhouette(x,labels):
    groups=np.unique(labels)
    if len(groups)<2 or len(groups)>=len(x): return float('-inf')
    out=[]
    for start in range(0,len(x),128):
        z=x[start:start+128]; ls=labels[start:start+128]
        # bound temporaries further in high-dimensional input
        dist=np.sqrt(np.maximum(0.,(z*z).sum(1)[:,None]+(x*x).sum(1)[None,:]-2*z@x.T)); dist[np.arange(len(z)),np.arange(start,start+len(z))]=0
        means=np.stack([dist[:,labels==g].mean(1) for g in groups],axis=1); own=np.searchsorted(groups,ls); n=np.array([(labels==g).sum() for g in groups])[own]
        a=means[np.arange(len(z)),own]*n/np.maximum(1,n-1); means[np.arange(len(z)),own]=np.inf; b=means.min(axis=1)
        out.extend(np.where(n==1,0,(b-a)/np.maximum(np.maximum(a,b),1e-12)))
    return float(np.mean(out))

def run(cfg,notify=lambda p,m:None):
    """Run from a worker. Writes a fresh directory. Returns serializable result."""
    cfg = dict(cfg)
    cfg.setdefault('k', 4)
    cfg.setdefault('smooth', False)
    cfg.pop("bench_sizes", None)
    cfg.pop("bench_extent", None)
    if cfg['k'] not in range(2,65) and cfg['k'] != 0:
        raise ValueError("Use K manual de 2 a 64, o 0 para explorar por silueta.")
    if not cfg['k'] and cfg.get('kmax',8) not in range(2,65):
        raise ValueError("Especifique un K máximo entre 2 y 64.")
    if int(cfg['block']) < 1 or int(cfg.get('train_pixels', 50000)) < 10:
        raise ValueError("Se requiere un bloque positivo y al menos diez píxeles de ajuste y prueba.")
    if int(cfg['points']) < 1 or int(cfg['points']) > 100000:
        raise ValueError("Solicite entre 1 y 100 000 puntos.")
    t0=time.perf_counter(); out=Path(cfg['output']); out.mkdir(parents=True,exist_ok=False)
    block=int(cfg['block']); seed=int(cfg['seed']); rng=np.random.default_rng(seed); inds=cfg['bands']; roles=cfg['roles']; idx=cfg.get('indices',[])
    train_salt, candidate_salt = rng.bit_generator.random_raw(2)
    if len(inds)!=len(roles) or not inds or len(set(inds))!=len(inds): raise ValueError('Configure bandas únicas.')
    known=[a for a in roles if a!='Other'];
    if len(known)!=len(set(known)): raise ValueError('No repita roles espectrales.')
    if not set(idx)<=set(available_indices(roles)): raise ValueError('Faltan bandas para índices seleccionados.')
    names=[f'B{i}:{role}' for i,role in zip(inds,roles)]+list(idx)
    with Raster(cfg['input']) as r:
        r.validate(inds)
        separation = Separation(cfg['min_distance'], r)
        meta = r.info()
        nwin = math.ceil(r.width/block)*math.ceil(r.height/block)
        pool = None
        cap = int(cfg.get('train_pixels', 50000))
        for j, w in enumerate(windows(r.width, r.height, block)):
            f, v = read_features(r, inds, roles, idx, w, cfg['smooth'])
            if v.any():
                keys = _priorities(v, w, r.width, train_salt)
                pool = pool_add(pool, f[v], keys, cap)
            notify(20*(j+1)/nwin,'Muestra global')
        if pool is None or len(pool[0])<10: raise ValueError('No hay suficientes píxeles válidos.')
        data=pool[1][np.argsort(pool[0])]; nv=min(1500,max(2,len(data)//5)); test=data[:nv]; train=data[nv:]; mean=train.mean(0,dtype=np.float64).astype(np.float32); scale=train.std(0,dtype=np.float64).astype(np.float32); scale[scale<1e-12]=1.; x=(train-mean)/scale; v=(test-mean)/scale
        if cfg.get('value_kind')=='reflectance':
            optical=[i for i,role in enumerate(roles) if role in ('Blue','Green','Red','Red Edge','NIR','SWIR')]
            if optical and (np.max(data[:,optical])>2 or np.min(data[:,optical])<-.5): raise ValueError('Valores incompatibles con reflectancia fraccional: verifica escala/offset o selecciona valores no confirmados.')
        auto=cfg['k']==0; ks=range(2,min(int(cfg.get('kmax',8)),len(train)-1)+1) if auto else [int(cfg['k'])]; models=[]; scores=[]
        for j,k in enumerate(ks):
            for rep in range(2 if auto else 1):
                notify(20+18*j/max(1,len(ks)),f'Ajuste K={k} · repetición {rep+1}')
                try: c=fit_minibatch(x,k,seed+101*k+rep,steps=80)
                except ValueError:
                    if not auto: raise
                    continue
                labs,dist=predict(v,c); s=silhouette(v,labs) if len(np.unique(labs))==k else float('-inf'); score={'k':k,'repeat':rep+1,'silhouette':s if np.isfinite(s) else None,'inertia_holdout':float(dist.mean())}; scores.append(score); models.append((s,k,c))
        if not models: raise ValueError('No fue posible entrenar el modelo.')
        if auto:
            # choose K by mean finite silhouette over repeated runs; choose best run within K
            by={k:[s for s,kk,c in models if kk==k and np.isfinite(s)] for k in ks}; by={k:v for k,v in by.items() if v}
            if not by: raise ValueError('No se obtuvo separación válida entre grupos.')
            bestk=max(by,key=lambda k:(np.mean(by[k]),-k)); _,k,c=max([m for m in models if m[1]==bestk],key=lambda m:m[0])
        else: _,k,c=models[0]
        # Order by first feature centroid; stable IDs for same model, not transferable across scenes.
        c=c[np.argsort(c[:,0],kind='stable')]
        counts=np.zeros(k,np.int64); sums=np.zeros((k,len(names)),float); squares=np.zeros_like(sums); candidates=[None]*k
        # Candidate reservoir is limited, and distance-constrained selection may fail; report shortfall.
        cand_cap=max(3000,min(30000,int(cfg['points'])*80)); dist_sums=np.zeros(k,float)
        with LabelWriter(out/'spectral_classes.tif',r) as writer:
            for j,w in enumerate(windows(r.width,r.height,block)):
                x0,y0,nx,ny=w; f,valid=read_features(r,inds,roles,idx,w,cfg['smooth']); a=f[valid]; image=np.zeros((ny,nx),np.uint16)
                if len(a):
                    lab,ds=predict((a-mean)/scale,c); image[valid]=lab+1; rows,cols=np.nonzero(valid)
                    priorities = _priorities(valid, w, r.width, candidate_salt)
                    for ci in range(k):
                        flag=lab==ci; aa=a[flag]; n=len(aa)
                        if not n: continue
                        counts[ci]+=n; sums[ci]+=aa.sum(axis=0,dtype=float); squares[ci]+=(aa.astype(float)**2).sum(axis=0); dist_sums[ci]+=np.sqrt(ds[flag]).sum(dtype=float)
                        keys=priorities[flag]; take=min(cand_cap,n); sel=np.argpartition(keys,take-1)[:take] if take<n else np.arange(n)
                        vals=np.column_stack([rows[flag][sel]+y0,cols[flag][sel]+x0,np.sqrt(ds[flag][sel]),aa[sel]])
                        candidates[ci]=pool_add(candidates[ci],vals,keys[sel],cand_cap)
                writer.write(w,image); notify(40+50*(j+1)/nwin,'Clasificación y estadísticas')
        if not counts.sum(): raise ValueError('No hay píxeles clasificados.')
        population = {ci:int(n) for ci,n in enumerate(counts) if n}
        quota = _quota(population, int(cfg['points']), cfg['allocation'])
        points, stats, profiles = [], [], []
        # Small strata first; exact separation from previously accepted points. Random candidate order.
        for ci in np.argsort(counts, kind="stable"):
            if not counts[ci]: continue
            keys,vals=candidates[ci]; accepted=0
            for nc,item in enumerate(vals[np.argsort(keys)]):
                if nc%256==0:notify(None,None)
                if accepted>=quota[ci]: break
                row,col=int(item[0]),int(item[1]); xx,yy=r.xy(row,col)
                if not separation.accept(row, col): continue
                accepted+=1
                p=dict(point_id=f'GS_{len(points)+1:05d}',cluster_id=int(ci+1),x_coord=xx,y_coord=yy,row=row,col=col,dist_cent=float(item[2]),class_id='',class_name='',label_stat='pending',ref_source='',confidence='',sample_set='pending',notes='')
                for bi,value in enumerate(item[3:]): p[f'f{bi+1:02d}']=float(value)
                points.append(p)
            avg=sums[ci]/counts[ci]; sd=np.sqrt(np.maximum(0,squares[ci]/counts[ci]-avg**2)); stats.append(dict(cluster_id=int(ci+1),pixels=int(counts[ci]),area_ha=float(counts[ci]*r.pixel_area/10000),area_pct=float(counts[ci]/counts.sum()*100),target=int(quota[ci]),samples=accepted,dist_cent_mean=float(dist_sums[ci]/counts[ci])))
            for name,m,s in zip(names,avg,sd): profiles.append(dict(cluster_id=int(ci+1),feature=name,mean=float(m),sd=float(s)))
        stats.sort(key=lambda s:s['cluster_id']); profiles.sort(key=lambda s:s['cluster_id']); points.sort(key=lambda p:(p['cluster_id'],p['point_id']))
        covered=sum(z['samples']>0 for z in stats); area_covered=sum(z['area_pct'] for z in stats if z['samples']>0)
        repstats=dict(strata_coverage_pct=100*covered/max(1,len(stats)),area_in_sampled_strata_pct=area_covered,requested_points=int(cfg['points']),generated_points=len(points),holdout_spectral_dist_mean=None,holdout_spectral_dist_p95=None)
        if points:
            sample_features=np.array([[p[f'f{j+1:02d}'] for j in range(len(names))] for p in points],np.float32); _,sdist=predict(v,(sample_features-mean)/scale); sdist=np.sqrt(sdist)
            repstats.update(holdout_spectral_dist_mean=float(sdist.mean()),holdout_spectral_dist_p95=float(np.percentile(sdist,95)))
        warnings=[]
        rare = [f"E{s['cluster_id']:02d} ({s['area_pct']:.2f} %)" for s in stats if s['area_pct'] < 1]
        if rare:
            warnings.append("Estratos con menos del 1 % del área válida: " + ", ".join(rare) +
                            ". Revise su cobertura y la cuota de campo antes de interpretar.")
        if any(m == 0 for m in quota.values()):
            warnings.append("La asignación proporcional omite estratos. Use la híbrida para reservar un punto por estrato.")
        if auto:
            warnings.append(f"K = {k} por silueta. Es un resultado exploratorio, sujeto a verificación de campo.")
        if len(points)<cfg['points']: warnings.append(f'Solo {len(points)} de {cfg["points"]} puntos. No se relajó la separación.')
        if int(cfg['points'])>cand_cap: warnings.append("La reserva de candidatos tiene un límite por estrato.")
        if len(stats)<k: warnings.append("Algún grupo del modelo no aparece en la clasificación final.")
        result=dict(output=str(out),raster=str(out/'spectral_classes.tif'),points=points,stats=stats,profiles=profiles,features=names,band_count=len(inds),k=k,wkt=r.wkt,warnings=warnings,metadata=meta,representativeness=repstats,value_kind=cfg.get('value_kind','digital'),elapsed=time.perf_counter()-t0,config=dict(cfg),scores=scores,model=dict(centroids=c.tolist(),mean=mean.tolist(),scale=scale.tolist()))
        notify(100,'Clasificación lista')
        return result
