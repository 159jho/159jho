# SPDX-License-Identifier: GPL-3.0-or-later
"""Diseño de sitios de muestreo sobre una población finita de celdas válidas.

Las coordenadas son centros de píxel en el CRS proyectado de entrada. La
malla usa origen uniforme independiente por estrato y no fuerza una cuota
exacta. No se escribe en disco ni se conserva el ráster completo en memoria.
"""
from collections import defaultdict, OrderedDict
import math
import numpy as np
from .raster import Raster


class _Population:
    """Muestreo sobre la rejilla común de Raster. El código −1 marca exclusión."""
    def __init__(self, path, bands, strata_path):
        d = self.raster = Raster(path)
        self.bands = list(map(int, bands))
        d.validate(self.bands)
        self.w, self.h = d.width, d.height
        self.gt, self.wkt, self.crs = d.gt, d.wkt, d.crs
        self.x, self.y = self.gt[0], self.gt[3]
        self.rx, self.ry, self.area = d.rx, d.ry, d.pixel_area
        self.st = Raster(strata_path) if strata_path else None
        if self.st is not None:
            s = self.st
            if s.count != 1:
                raise ValueError("El mapa de estratos debe contener una sola banda categórica.")
            if (s.width != self.w or s.height != self.h
                    or not np.allclose(s.gt, self.gt, rtol=0., atol=min(self.rx,self.ry)*1e-6)
                    or not self.crs.IsSame(s.crs)):
                raise ValueError("Los estratos requieren el mismo SRC, origen, resolución y extensión del ortomosaico.")
        self.cache = OrderedDict()

    def cells(self, win):
        valid = self.raster.valid(self.bands, win)
        if self.st is None:
            return np.where(valid, np.int32(0), np.int32(-1))
        a, ok = self.st.raw(1, win)
        valid &= ok & (a > 0)
        v = a[valid]
        if np.any(v > 2147483647) or np.any(v != np.floor(v)):
            raise ValueError("Los códigos de estrato deben ser enteros positivos de 32 bits.")
        codes = np.full(a.shape, -1, dtype='int32')
        codes[valid] = v
        return codes

    def at(self, r, c):
        if not 0 <= r < self.h or not 0 <= c < self.w:
            return -1
        y, x = r//128*128, c//128*128
        if (x,y) not in self.cache:
            if len(self.cache) >= 32:
                self.cache.popitem(last=False)
            self.cache[x,y] = self.cells((x,y,min(128,self.w-x),min(128,self.h-y)))
        else:
            self.cache.move_to_end((x,y))
        return int(self.cache[x,y][r-y,c-x])

    def windows(self, block):
        # Orden lineal idéntico para cualquier tamaño de bloque. Las franjas
        # no exceden un millón de celdas aunque se indique un bloque de 4096.
        cap = min(block**2, 1048576)
        width, height = min(cap,self.w), min(block,max(1,cap//self.w))
        for y in range(0,self.h,height):
            for x in range(0,self.w,width):
                yield x,y,min(width,self.w-x),min(height,self.h-y)

    def point(self, ident, k, r, c):
        x, y = self.raster.xy(int(r), int(c))
        return dict(point_id=str(ident),cluster_id=int(k),
                    x_coord=x,y_coord=y,row=int(r),col=int(c))


def _quota(counts,n,allocation):
    """Restos mayores con redistribución si algún estrato se agota."""
    if allocation not in ('equal','hybrid','proportional'):
        raise ValueError("Asignación desconocida.")
    if not counts or min(counts.values()) < 1 or not 0 < n <= sum(counts.values()):
        raise ValueError("El número de puntos debe ser positivo y no superar las celdas elegibles.")
    if allocation != 'proportional' and n < len(counts):
        raise ValueError("La asignación equitativa o híbrida requiere al menos un sitio por estrato.")
    keys = sorted(counts)
    count = np.array([counts[k] for k in keys],dtype=np.int64)
    q = np.full(len(keys), int(allocation=='hybrid'), dtype=np.int64)
    weights = np.ones(len(keys),dtype=float) if allocation=='equal' else count.astype(float)
    while q.sum() < n:
        active = q < count
        w = weights * active
        ideal = (n-int(q.sum()))*w / w.sum()
        whole = np.floor(ideal).astype(np.int64)
        q += np.minimum(whole,count-q)
        # En una ronda, como máximo un resto más por estrato con capacidad.
        left = n-int(q.sum())
        order = np.argsort(-(ideal-whole),kind='stable')
        order = order[q[order] < count[order]]
        q[order[:left]] += 1
    return {k:int(v) for k,v in zip(keys,q)}


def _lattice(frame, count, target, rng):
    # Separación cuadrada salvo la corrección para celdas no cuadradas o
    # franjas estrechas. Se conserva el área esperada por nodo.
    step = math.sqrt(count*frame.area/target)
    dx = np.clip(step/frame.rx, max(1,count/target/frame.h),
                 min(frame.w,count/target))
    dy = count/target/dx
    return step, float(dx), float(dy),float(rng.random()*dx),float(rng.random()*dy)


def _nodes(lo, size, step, offset):
    first = max(0,math.ceil((lo-offset)/step)-1)
    after = math.ceil((lo+size-offset)/step)+1
    a = np.floor(np.arange(first,after)*step+offset).astype(np.int64)
    return a[(a >= lo)&(a < lo+size)]


class Separation:
    """Índice espacial común en metros. Cada aceptación afecta a todos los estratos."""
    def __init__(self, distance, frame):
        if not np.isfinite(distance) or distance < 0:
            raise ValueError("La separación mínima debe ser finita y no negativa.")
        self.distance = float(distance)
        self.rx, self.ry = frame.rx, frame.ry
        self.bins = defaultdict(list)

    def accept(self, r, c):
        distance = self.distance
        if not distance:
            return True
        x, y = int(c)*self.rx, int(r)*self.ry
        i, j = math.floor(x/distance), math.floor(y/distance)
        if any((x-xx)**2+(y-yy)**2 < distance**2
               for ix in range(i-1, i+2) for jy in range(j-1, j+2)
               for xx,yy in self.bins.get((ix,jy),())):
            return False
        self.bins[i,j].append((x,y))
        return True


def _select(candidates, counts, quotas, distance, frame, rng):
    """Selección secuencial mediante una cuadrícula auxiliar de exclusión."""
    separation = Separation(distance, frame)
    selected = {k:[] for k in counts}
    for k in sorted(counts, key=lambda i:(counts[i],i)):
        pool = candidates[k]
        rng.shuffle(pool)
        for r,c in pool:
            if len(selected[k]) >= quotas[k]:
                break
            if separation.accept(r, c):
                selected[k].append((r,c))
    return selected


def sample(path, bands, method, n, seed, allocation='hybrid', min_distance=0.0,
           block=512, strata_path=None, notify=lambda p,m:None):
    """Genera muestras sin reemplazo o mallas sistemáticas en metros.

    Un estrato 0 identifica toda la superficie cuando se prescinde del mapa
    de estratos. La separación mínima transforma el diseño aleatorio en un
    diseño restringido, sin probabilidades simples de inclusión conocidas.
    """
    if method not in ('random','systematic','stratified','strat_systematic'):
        raise ValueError("Método de muestreo desconocido.")
    strat = method in ('stratified','strat_systematic')
    systematic = method in ('systematic','strat_systematic')
    if strat and not strata_path:
        raise ValueError("Seleccione el mapa de estratos del módulo 1.")
    if not np.isfinite(min_distance) or min_distance < 0:
        raise ValueError("La separación mínima debe ser finita y no negativa.")
    if systematic and min_distance:
        raise ValueError("En un diseño sistemático la separación depende de la propia malla.")
    if int(block)<1 or int(n) != n or n<1 or n>100000:
        raise ValueError("Especifique entre 1 y 100 000 sitios y un bloque positivo.")
    n,block = int(n),int(block)
    frame = _Population(path,bands,strata_path if strat else None)
    rng = np.random.default_rng(int(seed))
    counts, warnings = defaultdict(int), []
    tot = frame.w*frame.h
    seen = 0
    for win in frame.windows(block):
        a = frame.cells(win)
        codes,nums = np.unique(a,return_counts=True)
        if len(codes)>1025:
            raise ValueError("Demasiados estratos. Utilice una capa categórica de hasta 1024 grupos.")
        for k,num in zip(codes,nums):
            if k >= 0:
                counts[int(k)] += int(num)
        if len(counts)>1024:
            raise ValueError("El mapa tiene más de 1024 estratos. Revise los códigos.")
        seen += a.size
        notify(39.*seen/tot,"Censo de celdas elegibles")
    total = sum(counts.values())
    if total == 0:
        raise ValueError("El área de muestreo no contiene celdas elegibles.")
    if n > total:
        raise ValueError(f"Solo hay {total} celdas elegibles para {n} sitios solicitados.")
    quota = _quota(counts,n,allocation)
    candidates = {k:[] for k in counts}
    offsets = defaultdict(int)
    spacing, step_xy, lattice, ranks = {}, {}, {}, {}
    for k,m in quota.items():
        if not m:
            continue
        if systematic:
            step,dx,dy,ox,oy = _lattice(frame, counts[k],m,rng)
            spacing[k] = step
            step_xy[k] = [dx*frame.rx,dy*frame.ry]
            lattice[k] = (dx,dy,ox,oy)
        else:
            # Rango uniforme sin reemplazo en la secuencia de celdas válidas.
            # Con separación mínima, se evalúa una reserva aleatoria limitada.
            nt = min(counts[k], max(m,min(40000,max(512,m*30)))) if min_distance else m
            nt = min(nt,max(m,int(500000*m/n))) if min_distance else nt
            ranks[k] = np.sort(rng.choice(counts[k],size=nt,replace=False))
    if systematic:
        warnings.append("Malla con origen aleatorio. El recorte a celdas elegibles puede cambiar el número de sitios.")
        if any(abs(x-y)>1e-7 for x,y in step_xy.values()):
            warnings.append("La forma del ráster o del píxel requirió pasos rectangulares. Se conserva el área por nodo.")
    elif min_distance:
        warnings.append("Separación restringida con reserva aleatoria y prioridad a estratos pequeños. Las probabilidades de inclusión cambian.")
    if any(m==0 for m in quota.values()):
        warnings.append("La asignación proporcional deja estratos sin sitios. Para cubrirlos, considere la asignación híbrida.")
    seen = 0
    for win in frame.windows(block):
        x,y,w,h = win
        a = frame.cells(win)
        for val in np.unique(a):
            k = int(val)
            if k < 0 or quota[k] == 0:
                continue
            if systematic:
                dx,dy,ox,oy = lattice[k]
                cols = _nodes(x,w,dx,ox)
                rows = _nodes(y,h,dy,oy)
                if rows.size and cols.size:
                    iy,ix = np.nonzero(a[np.ix_(rows-y,cols-x)] == k)
                    candidates[k].extend(zip(rows[iy].tolist(),cols[ix].tolist()))
            else:
                ids = np.flatnonzero(a==k)
                lo,hi = offsets[k],offsets[k]+len(ids)
                p,q = np.searchsorted(ranks[k],[lo,hi])
                if q>p:
                    rr,cc = np.divmod(ids[ranks[k][p:q]-lo],w)
                    candidates[k].extend(zip((rr+y).tolist(),(cc+x).tolist()))
                offsets[k] = hi
        seen += a.size
        notify(39.+55.*seen/tot,"Distribución de sitios")
    if min_distance:
        chosen = _select(candidates,counts,quota,min_distance,frame,rng)
    else:
        chosen = candidates
    points,stats = [],[]
    for k in sorted(counts):
        nreal = len(chosen[k])
        for r,c in chosen[k]:
            points.append(frame.point(f"S{len(points)+1:05d}",k,r,c))
        stats.append(dict(cluster_id=k,pixels=counts[k],area_ha=counts[k]*frame.area/1e4,
                          area_pct=100*counts[k]/total,target=quota[k],samples=nreal))
        if nreal < quota[k] and min_distance:
            msg = f"Estrato {k}" if strat else "Área de muestreo"
            warnings.append(f"{msg} con {nreal} de {quota[k]} sitios. La reserva no cubrió la cuota con {min_distance:g} m de separación.")
        elif not nreal and quota[k] and systematic:
            warnings.append(f"La malla omitió el estrato {k}." if strat else "La malla quedó fuera del área elegible.")
    if not points:
        raise ValueError("La malla no intersectó celdas válidas. Revise la densidad, el origen o el método.")
    notify(100.,"Diseño completado")
    return dict(points=points,stats=stats,warnings=warnings,spacing=spacing,
                step_xy=step_xy,wkt=frame.wkt,resolution=(frame.rx,frame.ry),
                width=frame.w,height=frame.h,valid_pixels=total)


def subpoints(path,bands,points,seed,radius,per_site,strata_path=None):
    """Submuestras aleatorias en un disco de radio en metros.

    Cada centro cuenta como primera submuestra. Nunca se mezclan estratos
    ni se reutilizan coordenadas de otros sitios. Cada parent_id equivale a
    una unidad de análisis en el plan de muestras compuestas.
    """
    if not points:
        return [],[]
    if not np.isfinite(radius) or radius<=0 or int(per_site)!=per_site or per_site<1:
        raise ValueError("Se requiere radio positivo y un número entero de submuestras.")
    per_site = int(per_site)
    if len(points)*per_site>250000:
        raise ValueError("El plan supera 250 000 submuestras. Reduzca la cantidad solicitada.")
    rng = np.random.default_rng(int(seed))
    strat = any(int(p['cluster_id'])!=0 for p in points)
    if strat and not strata_path:
        raise ValueError("El muestreo por estratos requiere el mapa de grupos.")
    frame = _Population(path,bands,strata_path if strat else None)
    taken = {(int(p['row']),int(p['col'])) for p in points}
    if len(taken)!=len(points) or len({p['point_id'] for p in points})!=len(points):
        raise ValueError("Hay centros repetidos o identificadores de sitio duplicados.")
    dr = min(frame.h-1,math.floor(radius/frame.ry))
    dc = min(frame.w-1,math.floor(radius/frame.rx))
    output,warnings = [],[]
    for p in points:
        r,c = int(p['row']),int(p['col'])
        k = int(p['cluster_id'])
        parent = str(p['point_id'])
        if frame.at(r,c)!=k:
            raise ValueError(f"El centro {parent} no pertenece a su estrato o queda fuera de la máscara.")
        locations = [(r,c)]
        top,bottom = max(0,r-dr),min(frame.h-1,r+dr)
        left,right = max(0,c-dc),min(frame.w-1,c+dc)
        h,w = bottom-top+1,right-left+1
        if per_site>1:
            trials = min(w*h,max(128,per_site*60))
            for j in rng.choice(w*h,trials,replace=False):
                i1,i2 = divmod(int(j),w)
                rr,cc = top+i1,left+i2
                if ((rr,cc) in taken or ((rr-r)*frame.ry)**2+((cc-c)*frame.rx)**2>radius**2
                        or frame.at(rr,cc)!=k):
                    continue
                locations.append((rr,cc))
                taken.add((rr,cc))
                if len(locations) >= per_site:
                    break
        if len(locations)<per_site:
            warnings.append(f"{parent} obtuvo {len(locations)} de {per_site} submuestras dentro del radio y del estrato.")
        for j,(rr,cc) in enumerate(locations,1):
            pt = frame.point(f"{parent}_{j:02d}",k,rr,cc)
            pt.update(parent_id=parent,sub_id=j)
            output.append(pt)
    return output,warnings
