"""Informes PDF por módulo. Cartografía sobre las coordenadas nativas en metros."""
# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path
from collections import Counter
from threading import RLock
import math
import textwrap
import numpy as np
from osgeo import gdal, osr
from matplotlib.figure import Figure
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.font_manager import FontProperties
from matplotlib.lines import Line2D
from matplotlib.patches import Rectangle
from matplotlib.ticker import MaxNLocator, FuncFormatter
from matplotlib.colors import ListedColormap
from matplotlib import rc_context
from .common import METHOD as methods, ROLE as roles, color, VERSION
from .report_header import header_data, draw_header

_LOCK=RLock()
W,H=595.28,841.89
ink='#122f45'; muted='#455e70'; teal='#00766e'; blue='#126b96'; gold='#b25918'; faint='#d2dfe3'
alloc={'equal':'equitativa','hybrid':'híbrida','proportional':'proporcional'}
families={'exponential':'exponencial','spherical':'esférico','gaussian':'gaussiano'}
def method_title(r):
    name=methods[r['method']]
    if r['cfg']['min_distance']>0 and r['method'] in ('random','stratified'):
        name='Aleatorio con separación' if r['method']=='random' else 'Estratificado con separación'
    return name
def num(x,d=1):
    return '—' if x is None else f'{float(x):,.{d}f}'.replace(',',' ').replace('.',',')
def group(j):
    return f'E{int(j):02d}' if j else 'Total'
def font(sz,b=False):
    fn='IBMPlexSans_700Bold.ttf' if b else 'IBMPlexSans_400Regular.ttf'
    return FontProperties(fname=str(Path(__file__).parent/'font'/fn),size=sz)
def page_y(f,y):
    # Mantener el pie y la interpretación en su sitio. Se adapta el área de figura.
    return y+getattr(f,'_heading_space',0)*max(0,min(1,(678-y)/566))
def txt(f,x,y,t,sz=9,b=False,c=ink,ha='left'):
    y=page_y(f,y)
    return f.text(x/W,1-y/H,str(t),fontproperties=font(sz,b),color=c,ha=ha,va='top')
def line(f,x,y,x2,y2,c=faint,lw=.65):
    y,y2=page_y(f,y),page_y(f,y2)
    f.add_artist(Line2D([x/W,x2/W],[1-y/H,1-y2/H],transform=f.transFigure,color=c,lw=lw))
def square(f,x,y,w,h,c):
    y=page_y(f,y)
    f.add_artist(Rectangle((x/W,1-(y+h)/H),w/W,h/H,transform=f.transFigure,fc=c,ec='none'))
def box(f,x,y,w,h):
    top,bottom=page_y(f,y),page_y(f,y+h)
    return f.add_axes([x/W,1-bottom/H,w/W,(bottom-top)/H])
def paragraph(f,x,y,s,n=111,sz=9.8,step=13,c=ink):
    for t in textwrap.wrap(s,width=n,break_on_hyphens=False):
        txt(f,x,y,t,sz,c=c); y+=step
    return y
def page(m,title,sub,g,no):
    f=Figure(figsize=(W/72,H/72),facecolor='white')
    f._heading_space=draw_header(f,g['header'],title,sub,m,g['demo'],no)
    line(f,34,802,561,802)
    txt(f,34,811,f'GeoSampleLab   /   {VERSION} experimental',8,c=muted)
    txt(f,561,811,f'MÓDULO  {m}     •     PÁG.  {no:02d}',8,True,teal,'right')
    return f
def heading(f,x,y,letter,t):
    txt(f,x,y,letter,10,True,teal); txt(f,x+18,y,t,10,True)
def note(f,body,source='',y=683):
    line(f,34,y,561,y)
    txt(f,34,y+10,'Interpretación',10.3,True,teal)
    end=paragraph(f,34,y+27,body,108,9.5,12.5)
    if source: paragraph(f,34,max(765,end+4),source,129,8,10,muted)
def chart(a):
    for s in ('top','right'):a.spines[s].set_visible(False)
    for s in ('bottom','left'):a.spines[s].set_color('#b1c2c8')
    a.tick_params(length=2.5,pad=3,width=.6,colors=muted,labelsize=7.4)
    a.set_axisbelow(True);a.grid(axis='y',color='#dae4e8',lw=.52)
    a.yaxis.set_major_locator(MaxNLocator(nbins=5))
    a.yaxis.set_major_formatter(FuncFormatter(lambda v,i:f'{v:.3g}'.replace('.',',')))
def readmap(ds,b=1,n=1300):
    scale=min(n/max(ds.RasterXSize,ds.RasterYSize),1.)
    nx=max(1,round(ds.RasterXSize*scale));ny=max(1,round(ds.RasterYSize*scale))
    return ds.GetRasterBand(b).ReadAsArray(buf_xsize=nx,buf_ysize=ny)
def geom(r):
    ds=gdal.Open(str(r['cfg']['input']));g=ds.GetGeoTransform()
    ext=[g[0],g[0]+g[1]*ds.RasterXSize,g[3]+g[5]*ds.RasterYSize,g[3]]
    sr=osr.SpatialReference();sr.ImportFromWkt(ds.GetProjection());auth=sr.GetAuthorityCode(None)
    crs=('EPSG '+str(auth) if auth else 'SRC proyectado')+'  ·  '+str(sr.GetAttrValue('PROJCS') or '')[:42]
    demo=ds.GetMetadataItem('GSL_DEMO')=='YES' or bool(r.get('demo'))
    bands=r['cfg']['bands'];z=readmap(ds,bands[0]);ok=np.isfinite(z)
    for j in bands:
        b=ds.GetRasterBand(j); arr=readmap(ds,j)
        ok&=(b.GetMaskBand().ReadAsArray(buf_xsize=z.shape[1],buf_ysize=z.shape[0])>0)&np.isfinite(arr)
        if b.GetNoDataValue() is not None:ok&=(arr!=b.GetNoDataValue())
    for j in range(1,ds.RasterCount+1):
        if ds.GetRasterBand(j).GetColorInterpretation()==gdal.GCI_AlphaBand:ok&=readmap(ds,j)>0
    return dict(ext=ext,crs=crs,demo=demo,mask=ok,res=(g[1],-g[5]),nx=ds.RasterXSize,ny=ds.RasterYSize)
def classes(path,mask=None):
    if not path:return None
    ds=gdal.Open(str(path))
    data=readmap(ds)
    if mask is None:return data
    # En M2 la población es la intersección de las dos máscaras de validez.
    band=ds.GetRasterBand(1)
    valid=mask & np.isfinite(data) & (data>0) & (data<=2147483647) & (data==np.floor(data))
    if band.GetNoDataValue() is not None:valid&=data!=band.GetNoDataValue()
    valid&=band.GetMaskBand().ReadAsArray(buf_xsize=data.shape[1],buf_ysize=data.shape[0])>0
    return np.where(valid,data,0).astype(np.int32)
def drawmap(f,rect,geo,cls=None,points=(),small=False,values=None,continuous=None,subs=(),cmap='viridis',opaque=False):
    a=box(f,*rect);e=geo['ext'];x0,x1,y0,y1=e
    if continuous is not None:
        artist=a.imshow(continuous,extent=e,interpolation='nearest',cmap=cmap)
    elif cls is not None:
        from matplotlib.colors import to_rgb
        ids,idx=np.unique(cls,return_inverse=True)
        col=np.asarray([to_rgb(color(j)) if j else (1.,1.,1.) for j in ids],dtype=np.float32)[idx].reshape((*cls.shape,3))
        a.imshow(col,extent=e,interpolation='nearest',alpha=1 if opaque else (.65 if small else .82))
    else:
        a.imshow(geo['mask'].astype(int),extent=e,cmap=ListedColormap(['white','#deebe9']),vmin=0,vmax=1,interpolation='nearest')
    if len(subs):
        a.scatter([q['x_coord'] for q in subs],[q['y_coord'] for q in subs],s=4,c=gold,lw=.2,edgecolors='white',zorder=3)
    if values is not None:
        xy,z=values;artist=a.scatter(*xy.T,c=z,cmap=cmap,s=max(9,min(40,3000/len(z))),edgecolor=ink,lw=.4,zorder=4)
    if len(points):
        s=(9 if small else 16)*min(1,(120/len(points))**.6)
        a.scatter([q['x_coord'] for q in points],[q['y_coord'] for q in points],s=s,c=ink,edgecolors='white',lw=min(.57,.25*math.sqrt(s)) if opaque else .57,zorder=4)
    a.axis([x0,x1,y0,y1]);a.set_aspect('equal')
    a.tick_params(colors=muted,labelsize=6.7 if small else 7.2,length=2,width=.55,pad=2)
    for ax in (a.xaxis,a.yaxis):
        ax.set_major_locator(MaxNLocator(nbins=3 if small else 4,prune='both',min_n_ticks=2))
        ax.set_major_formatter(FuncFormatter(lambda val,i: str(int(round(val))) if min(x1-x0,y1-y0)>10 else str(round(val,2))))
    for sp in a.spines.values():sp.set_lw(.6);sp.set_color('#9cb1b9')
    # Barra en metros y norte de cuadrícula, con contraste sobre el fondo.
    ww=x1-x0;hh=y1-y0
    u=10**math.floor(math.log10(ww*.2));bar=max(t*u for t in [1,2,5,10] if t*u<=ww*.2)
    X=x0+ww*.055;Y=y0+.065*hh
    for tone,lw in [('white',3.4),(ink,1.35)]:a.plot([X,X+bar],[Y,Y],lw=lw,c=tone,zorder=5)
    a.text(X+bar/2,Y+.022*hh,f'{bar:g} m',ha='center',va='bottom',fontsize=6.6,color=ink,bbox=dict(facecolor='white',edgecolor='none',pad=.55,alpha=.94),zorder=6)
    a.text(.95,.935,'N',ha='center',va='center',transform=a.transAxes,weight='bold',fontsize=7.4,color=ink,bbox=dict(fc='white',ec='none',pad=.6))
    a.annotate('',xy=(.95,.91),xytext=(.95,.79),xycoords='axes fraction',arrowprops={'arrowstyle':'-|>','color':ink,'lw':1.1,'mutation_scale':8})
    return artist if values is not None or continuous is not None else a
def spatialtext(f,g,y):
    txt(f,34,y,'Este y norte de cuadrícula (m)   •   '+g['crs']+'   •   Blanco fuera del área válida.',7.6,c=muted)
def multi(stats):
    return len(stats)>12 or any(z['cluster_id']>999 for z in stats)
def keys(f,y,stats,x=34):
    n=len(stats)
    if multi(stats):
        txt(f,x,y,f'{n} estratos. Consulte la leyenda y las cuotas completas en el anexo de estratos.',8.1,True,teal)
    else:
        for j,h in enumerate(stats):
            t=x+j*min(61,515/n)
            square(f,t,y+2,8,8,color(h['cluster_id']));txt(f,t+12,y,group(h['cluster_id']),8)
def metrics(f,x,y,items,step=47):
    for a,b in items:
        txt(f,x,y,a,8.2,c=muted);txt(f,x,y+11,b,14,True);y+=step
def table(f,y,headers,rows,coords,dy=18,sz=8.4):
    for j,(x,h) in enumerate(zip(coords,headers)):txt(f,x,y,h,sz,True,teal,ha='left' if not j else 'right')
    line(f,34,y+14,561,y+14)
    for i,row in enumerate(rows):
        yy=y+19+i*dy
        for j,(x,h) in enumerate(zip(coords,row)):txt(f,x,yy,h,sz,ha='left' if not j else 'right')
        line(f,34,yy+dy-4,561,yy+dy-4,lw=.35)
def nn(points):
    if len(points)<2:return None
    xy=np.array([[v['x_coord'],v['y_coord']] for v in points])
    buf=[]
    for i in range(0,len(xy),128):
        d=np.hypot(*(xy[i:i+128,None]-xy[None]).transpose(2,0,1));d[np.arange(len(d)),i+np.arange(len(d))]=np.inf
        buf.extend(d.min(axis=1))
    return np.array(buf)
def more_tables(pdf,r,g):
    stats=r['stats']
    if r.get('comparison') and not multi(stats):
        stats=next((v['stats'] for v in r['comparison'] if multi(v['stats'])),stats)
    if not multi(stats):return
    for offset in range(0,len(stats),24):
        part=stats[offset:offset+24]
        f=page(f"{r['module']:02d}",'Leyenda y cuotas por estrato',
               f"Detalle de {offset+1} a {offset+len(part)} de {len(stats)} estratos  •  El área se calcula a resolución nativa.",g,pdf.get_pagecount()+1)
        heading(f,34,139,'A','Distribución de la muestra')
        rows=[[group(z['cluster_id']),num(z['pixels'],0),num(z['area_ha'],4),num(z['area_pct'],2),
            str(z['target']),str(z['samples'])] for z in part]
        table(f,170,['Código','Píxeles','ha','Área (%)','Meta','Sitios'],rows,[55,212,320,402,484,560],19,8.8)
        for j,z in enumerate(part):square(f,34,191+19*j,10,9,color(z['cluster_id']))
        note(f,'Los colores identifican los códigos del mapa. Un estrato sin sitios queda sin representación en el diseño seleccionado. Para incluir estratos pequeños, revise la asignación y la distancia mínima.')
        pdf.savefig(f,dpi=300)

def mapspectral(pdf,r,g):
    cfg=r['cfg'];p=r['points'];s=r['stats'];k=r['k'];area=sum(z['area_ha'] for z in s)
    verified=sum(q.get('label_stat')=='verified' for q in p)
    f=page('01','Estratos espectrales y puntos candidatos',f'{len(p)} puntos ubicados de {cfg["points"]} solicitados   •   Asignación {alloc[cfg["allocation"]]}   •   Separación mínima solicitada de {num(cfg["min_distance"])} m',g,1)
    heading(f,34,132,'A','Distribución por estrato')
    drawmap(f,(75,157,359,244),g,g['strata'],p)
    excluded=100*(1-sum(z['pixels'] for z in s)/(g['nx']*g['ny']))
    summaries=[('Superficie válida',num(area,3)+' ha'),('Área excluida del ráster',num(excluded)+' %'),
               ('Grupos presentes',str(len(s))),('Puntos por ha',num(len(p)/area)),
               ('Puntos verificados',f'{verified} / {len(p)}'),
               ('Píxel en X e Y (m)',' × '.join(f'{v:.4g}'.replace('.',',') for v in g['res']))]
    for t,(label,value) in enumerate(summaries):
        yy=157+42*t
        txt(f,451,yy,label,8.2,c=muted)
        txt(f,451,yy+11,value,min(14,178/max(1,len(value))),True)
    keys(f,424,s)
    spatialtext(f,g,445)
    heading(f,34,474,'B','Superficie y muestras por estrato')
    selected=sorted(s,key=lambda z:-z['area_ha'])[:8] if multi(s) else s
    if multi(s):txt(f,560,474,'Hasta ocho de mayor superficie',8,True,teal,'right')
    table(f,499,['Grupo','ha','Área (%)','Objetivo','Ubicados','Puntos/ha'],[[group(z['cluster_id']),num(z['area_ha'],3),num(z['area_pct']),z['target'],z['samples'],num(z['samples']/z['area_ha'])] for z in selected],[34,148,249,349,456,560],min(23,157/len(selected)),8.2)
    high=max(s,key=lambda z:z['area_pct']);nnv=nn(p)
    a=f"{group(high['cluster_id'])} concentra el {num(high['area_pct'])} % de la superficie y recibió {high['samples']} puntos."
    if nnv is not None:a+=f' La mediana de la distancia al vecino más cercano es {num(np.median(nnv))} m.'
    if len(p)<cfg['points']:a+=' La selección quedó por debajo de la meta. Revise las restricciones.'
    a+=' Los puntos representan candidatos. Verifique cada cobertura antes de entrenar un clasificador.'
    note(f,a,'Método. MiniBatch K-means global con inicialización k-means++ sobre variables estandarizadas. Los puntos oscuros indican las ubicaciones. Las zonas blancas incluyen celdas sin datos o con índices indefinidos.',y=682)
    pdf.savefig(f,dpi=300)
    bands=cfg.get('source_bands',cfg['bands'])
    channel_roles=cfg.get('source_roles',cfg['roles'])
    f=page('01','Perfiles espectrales y selección de grupos',f'{g["nx"]} × {g["ny"]} píxeles   •   {len(bands)} bandas   •   Bloque de {cfg["block"]} px   •   Semilla {cfg["seed"]}',g,2)
    heading(f,34,137,'A','Media y desviación estándar de cada banda')
    a=box(f,79,175,463,175);chart(a)
    xx=np.arange(len(bands))
    for z in selected:
        j=z['cluster_id'];q=[u for u in r['profiles'] if u['cluster_id']==j][:len(xx)]
        a.errorbar(xx,[u['mean'] for u in q],yerr=[u['sd'] for u in q],color=color(j),ls='-',lw=1.4,marker='o',ms=4,capsize=2,elinewidth=.65)
    labels=[roles.get(t,t) for t in channel_roles]
    spectral_ticks=['B'+str(b)+(' · ' if len(xx)<=6 else '\n')+l for b,l in zip(bands,labels)]
    a.set_xticks(xx,spectral_ticks,fontsize=7.2 if len(xx)<=9 else 6.6)
    if len(xx)>1:a.set_xlim(-.5,len(xx)-.5)
    optical=all(role in ('Blue','Green','Red','Red Edge','NIR','SWIR') for role in channel_roles)
    reflectance=cfg['value_kind']=='reflectance' and optical
    a.set_ylabel('Reflectancia declarada' if reflectance else 'Valor de banda',fontsize=8.3)
    keys(f,388,selected)
    if multi(s):txt(f,34,402,'Perfiles y barras de los ocho grupos con mayor área. La tabla anexa contiene todos los grupos.',7.8,c=muted)
    heading(f,34,426,'B','Superficie por estrato' if cfg['k'] else 'Separación de los grupos')
    d={}
    for v in r['scores']:
        if v['silhouette'] is not None:d.setdefault(v['k'],[]).append(v['silhouette'])
    a=box(f,77,463,258,156);chart(a)
    ks=sorted(d);means=[np.mean(d[t]) for t in ks]
    if cfg['k']:
        positions=np.arange(len(selected))
        a.bar(positions,[z['area_pct'] for z in selected],width=.72,color=[color(z['cluster_id']) for z in selected])
        a.set_xticks(positions,[group(z['cluster_id']) for z in selected],fontsize=7)
        a.set_xlabel('Estrato espectral',fontsize=8.1)
        a.set_ylabel('Superficie válida (%)',fontsize=8.1)
    else:
        a.set_xlabel('Número de grupos (K)',fontsize=8.1)
        a.set_ylabel('Silueta media',fontsize=8.1)
        if ks:
            a.plot(ks,means,lw=1.3,color=blue,marker='o',ms=4)
            if k in ks:a.scatter(k,np.mean(d[k]),s=42,color=gold,edgecolor='white',lw=.7,zorder=6)
            a.set_xticks(ks[::max(1,math.ceil(len(ks)/12))])
            for kk in ks:a.scatter([kk]*len(d[kk]),d[kk],s=12,edgecolor=blue,fc='white',lw=.7)
        else:a.text(.5,.5,'Silueta sin estimar',ha='center',transform=a.transAxes)
    metrics(f,376,461,[('Selección de K','Manual' if cfg['k'] else 'Automática'),('K utilizado',str(k)),('Silueta media para ese K',num(np.mean(d[k]),3) if k in d else 'Sin estimar')],52)
    sc='Se utilizó K manual como hipótesis de agrupación.' if cfg['k'] else f'K = {k} obtuvo la mayor silueta media entre los valores evaluables. Los círculos vacíos muestran las repeticiones.'
    band=np.array([[u['mean'] for u in r['profiles'] if u['cluster_id']==z['cluster_id']][:len(xx)] for z in s])
    j=int(np.ptp(band,axis=0).argmax())
    if reflectance:sc+=f" La mayor diferencia entre medias de grupo aparece en B{cfg['bands'][j]} ({labels[j]}), con una amplitud de {num(np.ptp(band[:,j]),3)}."
    elif not optical:sc+=' Compare los estratos dentro de cada banda. Las unidades y escalas pueden variar entre bandas.'
    sc+=' La separación espectral por sí sola no valida las categorías de cobertura.'
    extra=', '.join(cfg.get('indices',[])) or 'ninguno'
    if cfg.get('dem'):extra+=' · DEM bilineal solo en el ajuste'
    if cfg.get('smooth'):extra+=' · media móvil 3 × 3'
    note(f,sc,f'Índices adicionales en el ajuste · {extra}. Las barras de error indican la dispersión dentro del grupo. NIR indica infrarrojo cercano. Método de silueta según Rousseeuw (1987), doi.org/10.1016/0377-0427(87)90125-7.')
    pdf.savefig(f,dpi=300)

def _design_cdf(f,distances):
    """Distribuciones empíricas entre sitios. Las submuestras no son réplicas."""
    heading(f,34,340,'C','Distancia al vecino más cercano · distribución acumulada')
    if all(ds is None for ds in distances):
        square(f,34,368,527,124,'#eff5f5')
        txt(f,49,385,'Distancias sin estimar',12,True,teal)
        paragraph(f,49,415,'Cada diseño contiene un único sitio. Para estudiar la separación espacial, aumente la meta de sitios y compruebe cuántos se ubicaron dentro del área válida. Las submuestras de una misma muestra compuesta no se cuentan como sitios adicionales.',95,9.4,13,muted)
        return
    a=box(f,74,370,275,129);chart(a)
    a.set_xlabel('Distancia (m)',fontsize=8.1)
    a.set_ylabel('Sitios acumulados (%)',fontsize=8.1)
    a.set_ylim(0,103);a.set_yticks([0,25,50,75,100])
    a.xaxis.set_major_locator(MaxNLocator(nbins=6))
    a.xaxis.set_major_formatter(FuncFormatter(lambda v,i:f'{v:.4g}'.replace('.',',')))
    xmax=1.04*max((float(v.max()) for v in distances if v is not None),default=1.)
    a.set_xlim(0,xmax);a.axhline(50,color=muted,lw=.7,ls=':')
    for j,ds in enumerate(distances):
        col=(blue,gold)[j];label=('A   Aleatorio','B   Sistemático')[j]
        y=368+j*39
        txt(f,378,y,label,9,True,col)
        if ds is None:
            txt(f,378,y+14,'Un solo sitio. Sin distancias.',8.2,c=muted)
            continue
        xx=np.r_[0,np.sort(ds),xmax];yy=np.r_[0,100*np.arange(1,len(ds)+1)/len(ds),100]
        a.step(xx,yy,where='post',color=col,lw=1.65,ls='--' if j else '-',label=label[0])
        txt(f,378,y+14,'Percentil 90   '+num(np.percentile(ds,90),2)+' m',8.5,c=ink)
    a.legend(loc='lower right',fontsize=7.2,frameon=True,facecolor='white',edgecolor='white')
    paragraph(f,378,454,'La altura de la curva indica qué porcentaje de sitios tiene otro sitio a esa distancia o menos.',40,8.6,11.5,muted)

def plan(pdf,r,g):
    def sites(count):
        return '1 sitio' if count==1 else f'{count} sitios'
    cfg=r['cfg'];p=r['points'];sub=r.get('subpoints',[]);s=r['stats'];strat=r['method'].startswith('strat')
    n=len(p);n0=cfg['points'];ha=sum(t['area_ha'] for t in s);ads=r['method'] in ('systematic','strat_systematic')
    comp=r.get('comparison')
    cls=g['strata'] if strat or comp else None
    # El recuento a resolución nativa evita inferir áreas desde la miniatura.
    alert=''
    if comp:
        cells={v['method']:sum(h['pixels'] for h in v['stats']) for v in comp}
        base=cells['random'];lost=base-cells.get('stratified',base)
        if lost>0:
            loss=100*lost/base
            pct=num(loss,2)+' %' if loss>=.01 else '<0,01 %'
            alert=f'Áreas distintas. La estratificación excluye {num(lost,0)} celdas adicionales ({pct}).'
    title=method_title(r)
    f=page('02','Plan de muestreo de suelos',title+f'   •   Meta de {sites(n0)}   •   Semilla {cfg["seed"]}'+('   •   Asignación '+alloc[cfg['allocation']] if strat else ''),g,1)
    if alert and strat:txt(f,34,112,alert,8.4,True,gold)
    heading(f,34,130,'A','Sitios de recolección y superficie elegible')
    drawmap(f,(75,157,359,244),g,cls if strat else None,p,subs=[q for q in sub if q['sub_id']>1],opaque=True)
    items=[('Sitios ubicados / meta',f'{n} / {n0}'),('Área elegible',num(ha,3)+' ha'),('Densidad de sitios',num(n/ha)+' / ha'),('Submuestras totales' if sub else 'Muestras individuales',str(len(sub) or n)),('Profundidad',f"{cfg['depth_from']:g}–{cfg['depth_to']:g} cm" if cfg.get('depth_to') else 'Sin definir')]
    for j,(label,val) in enumerate(items):
        y=156+46*j
        txt(f,454,y,label,8.2,c=muted)
        txt(f,454,y+11,val,min(14,175/len(val)),True)
    if strat:keys(f,421,s)
    else:txt(f,34,421,'El fondo verde grisáceo representa la superficie elegible.',8.2,c=muted)
    spatialtext(f,g,443)
    heading(f,34,471,'B','Distancia al vecino más cercano')
    dv=nn(p);a=box(f,73,503,199,128);chart(a)
    if dv is not None:
        a.hist(dv,bins=min(12,max(4,int(np.sqrt(n)))),color=blue,edgecolor='white',lw=.7)
        a.axvline(np.median(dv),color=gold,ls='--',lw=1.6)
        if dv.min()==dv.max():a.set_xlim(left=max(0,dv.min()-.55))
    else:
        a.axis('off')
        a.text(.5,.5,'Un solo sitio.\nNo hay distancias que calcular.',ha='center',transform=a.transAxes,fontsize=9,color=muted)
    a.xaxis.set_major_formatter(FuncFormatter(lambda v,i:f'{v:.4g}'.replace('.',',')))
    a.xaxis.set_major_locator(MaxNLocator(nbins=5))
    a.set_ylabel('Sitios',fontsize=8.3);a.yaxis.set_major_locator(MaxNLocator(integer=True,nbins=5))
    a.yaxis.set_major_formatter(FuncFormatter(lambda v,i:f'{v:.0f}'))
    a.set_xlabel('Distancia (m)',fontsize=8.3)
    if strat and multi(s):
        heading(f,307,471,'C','Cobertura de los estratos')
        covered=sum(bool(t['samples']) for t in s)
        percent=sum(t['area_pct'] for t in s if t['samples'])
        metrics(f,320,505,[('Estratos con sitios',f'{covered} de {len(s)}'),('Área en estratos con sitios',num(percent,2)+' %'),('Cuota y sitios por código','Ver anexo')])
    elif strat:
        heading(f,307,471,'C','Sitios por estrato')
        a=box(f,340,503,213,105);chart(a);xx=np.arange(len(s));w=.38
        for j,(label,key,col) in enumerate([('Meta','target','#adc1ca'),('Sitios','samples',teal)]):
            vals=[t[key] for t in s];y=630+j*13
            a.bar(xx+(j-.5)*w,vals,w,color=col)
            square(f,302,y+1,7,7,col);txt(f,313,y,label,7.2,True)
            for i,val in enumerate(vals):
                txt(f,340+(i+.5)*213/len(s),y,val,6.6 if len(s)>9 else 7.2,bool(j),ink if j else muted,'center')
        a.set_xlim(-.5,len(s)-.5)
        a.set_xticks(xx,[group(t['cluster_id']) for t in s])
        a.tick_params(axis='x',labelsize=6.6 if len(s)>9 else 7.2)
        a.yaxis.set_major_locator(MaxNLocator(integer=True,nbins=5))
        a.yaxis.set_major_formatter(FuncFormatter(lambda v,i:f'{v:.0f}'))
    else:
        heading(f,307,471,'C','Resumen del diseño')
        metrics(f,320,507,[('Tipo de muestra','Compuesta' if sub else 'Individual'),('Mediana del vecino más cercano',num(np.median(dv),2)+' m' if dv is not None else 'Sin estimar'),('Paso nominal de malla' if ads else 'Separación mínima solicitada',num(next(iter(r['spacing'].values())) if ads else cfg['min_distance'],2)+' m')])
    if ads:
        atext='La malla de origen aleatorio se recorta al área elegible.'
        if n!=n0:atext+=f' El plan incluye {sites(abs(n-n0))} {"por encima" if n>n0 else "por debajo"} de la meta.'
    elif cfg['min_distance']:
        atext=f"La separación mínima de {num(cfg['min_distance'],2)} m modifica las probabilidades de inclusión."
        if n<n0:atext+=f' El plan quedó {sites(n0-n)} por debajo de la meta.'
    else:atext='Se seleccionaron celdas al azar sin reemplazo.'
    if strat and any(not z['samples'] for z in s):atext+=' Hay estratos sin sitios.'
    if dv is not None:atext+=f' La mediana al vecino más cercano fue de {num(np.median(dv),2)} m (línea discontinua).'
    if sub:
        counts=Counter(q['parent_id'] for q in sub)
        quota=cfg['per_site'];short=sum(counts[str(q['point_id'])]<quota for q in p)
        atext+=f" Se ubicaron {len(sub)} de {n*quota} submuestras para {sites(n)} (meta de {quota} por sitio en {num(cfg['radius'],2)} m de radio)."
        if short:atext+=f' Cuota incompleta en {sites(short)}. Revise el radio y la resolución.'
    ref='Los círculos oscuros indican los sitios.'+(' El centro cuenta como primera submuestra. Las demás se muestran en ocre y pueden superponerse. Cada sitio aporta una unidad de análisis.' if sub else ' Cada punto indica una muestra individual.')+' Verifique la accesibilidad en campo. Brus (2019), doi.org/10.1016/j.geoderma.2018.07.036.'
    if r.get('soil_error'):
        ref='Anexo de suelo omitido. Revise el CSV y las mediciones. El plan de campo se conserva.'
    note(f,atext,ref,y=678)
    pdf.savefig(f,dpi=300);page_no=2
    if comp:
        medians=[];distances=[];rows=[];strata=None
        f=page('02','Comparación de los diseños de muestreo',f'Meta de {sites(n0)}   •   Semilla {cfg["seed"]}   •   Cada punto oscuro representa un sitio.',g,2)
        if alert:txt(f,34,112,alert,8.4,True,gold)
        for j,v in enumerate(comp):
            x=34+270*(j%2);y=132+208*(j//2)
            is_strat=v['method'].startswith('strat')
            if is_strat:strata=v['stats']
            heading(f,x,y,chr(65+j),method_title(v))
            drawmap(f,(x+38,y+22,207,138),g,cls if is_strat else None,v['points'],True,opaque=True)
            ds=dv if v['method']==r['method'] else nn(v['points'])
            med=float(np.median(ds)) if ds is not None else None
            medians.append(med);distances.append(ds)
            nv=len(v['points']);area=sum(h['area_ha'] for h in v['stats'])
            rows.append([method_title(v),num(area,3),n0,nv,num(nv/area)])
            caption='Mediana al vecino de '+num(med,2)+' m' if med is not None else 'Sin distancia entre sitios'
            txt(f,x+39,y+178,f'{sites(nv)}   ·   {caption}',8.1,True,teal if v['method']==r['method'] else muted)
        if strata:keys(f,533,strata)
        else:_design_cdf(f,distances)
        spatialtext(f,g,548)
        table(f,568,['Método','Área (ha)','Meta','Sitios','Sitios/ha'],rows,[34,262,355,449,561],19)
        msg=f"El diseño elegido es {title.lower()} y contiene {sites(n)}. "
        if all(x is not None for x in medians):
            if min(medians)==max(medians):msg+=f"Los diseños coinciden en la mediana al vecino más cercano ({num(medians[0],2)} m). "
            else:msg+=f"Las medianas de distancia al vecino más cercano varían entre {num(min(medians),2)} y {num(max(medians),2)} m. "
            msg+='Una mayor separación puede favorecer la dispersión, pero reduce la información a corta distancia.'
        else:msg+='Para calcular la distancia al vecino más cercano se requieren al menos dos sitios por diseño.'
        if alert:
            msg=f"El diseño elegido es {title.lower()} y contiene {sites(n)}. La estratificación cambia el área elegible. Parte de la diferencia observada puede deberse a las celdas excluidas. Para aislar el efecto del diseño, repita la comparación con una máscara común."
        ref=('Los cuatro diseños comparten la superficie elegible. C y D usan además las cuotas de cada estrato, representado por su color.' if strata else 'Ambos diseños usan las mismas celdas elegibles. Las distancias se calculan entre sitios, sin incluir submuestras adicionales.')
        note(f,msg,ref+' Lark y Marchant (2018), doi.org/10.1016/j.geoderma.2017.12.022.',y=683 if strata else 655)
        pdf.savefig(f,dpi=300);page_no+=1
    if r.get('soil'):
        from .appendix import soil_pages
        soil_pages(pdf,r,g,page_no)
class _Report(PdfPages):
    def savefig(self,figure,**kwargs):
        super().savefig(figure,**kwargs)
        if self.preview_dir:
            figure.savefig(str(self.preview_dir / f"vista_{self.get_pagecount():02d}.png"),dpi=144,format="png")
def build_pdf(r,path):
    with _LOCK,rc_context({'font.family':'DejaVu Sans','axes.labelcolor':ink,'text.color':ink,'axes.unicode_minus':False,'pdf.fonttype':42,'text.usetex':False,'savefig.bbox':None}):
        # Las miniaturas y la máscara pertenecen al cálculo. Los datos originales
        # y el ráster temporal de M1 no se vuelven a abrir al editar el encabezado.
        if '_report_map' not in r:
            geo=geom(r)
            if r['module']==1:
                geo['strata']=classes(r['raster'])
            else:
                geo['strata']=classes(r['cfg'].get('strata_path'),geo['mask']) if (r.get('comparison') or r['method'].startswith('strat')) else None
            r['_report_map']=geo
        h=header_data(r['cfg'])
        g=dict(r['_report_map'],header=h)
        meta={'Author':h['author'],'Creator':'GeoSampleLab '+VERSION,'Subject':h['description'],
              'Title':(h['title'] or 'GeoSampleLab · Informe M'+str(r['module']))+(' · Simulación' if g['demo'] else '')}
        with _Report(str(path),metadata=meta) as pdf:
            pdf.preview_dir=Path(path).parent if r["cfg"].get("preview") else None
            (mapspectral if r['module']==1 else plan)(pdf,r,g)
            more_tables(pdf,r,g)
            mask_table(pdf,r,g)

def mask_table(pdf,r,g):
    cfg=r['cfg']
    prep=cfg.get('preparation') or {}
    filtered=prep.get('excluded_pixels') or {}
    if not (cfg.get('aoi') or cfg.get('exclude') or cfg.get('dem') or
            cfg.get('manual_nodata') is not None or prep.get('auto_zero_applied') or
            r.get('soil_error') or cfg.get('smooth') or
            any(0 < z['area_pct'] < 1 for z in r['stats'])):return
    total=g['nx']*g['ny']
    n=sum(z['pixels'] for z in r['stats'])
    area=g['res'][0]*g['res'][1]/10000
    f=page(f"{r['module']:02d}",'Control de la superficie de estudio',
           'Píxeles a resolución original   •   Cada celda excluida se cuenta una sola vez.',g,pdf.get_pagecount()+1)
    heading(f,34,134,'A','Máscaras y área elegible')
    def row(name,x):return [name,num(x,0),num(x*area,4),num(100*x/total,2)]
    labels={'native':'Máscara, alfa o NoData del archivo','background':'Fondo coincidente en todas las bandas',
            'outside_aoi':'Fuera del polígono de estudio','exclusion':'Polígonos de exclusión',
            'dem':'Sin dato válido de elevación','strata':'Fuera de los estratos válidos'}
    rows=[row('Extensión del ráster',total)]
    for k,v in filtered.items():
        if v:rows.append(row(labels.get(k,k),v))
    extra=total-n-sum(filtered.values())
    if extra>0:rows.append(row('Otras celdas sin valor válido',extra))
    rows.extend([row('Exclusión total',total-n),row('Área elegible',n)])
    table(f,164,['Concepto','Píxeles','ha','% de la escena'],rows,[34,348,454,560],21,8.9)
    top=211+21*len(rows)
    heading(f,34,top,'B','Huella válida y superficie útil')
    valid=g['mask'].copy()
    if g.get('strata') is not None:
        valid&=g['strata']>0
    # M1 representa la clasificación final. En M2 se usa la huella común.
    height=min(173,545-top)
    drawmap(f,(77,top+22,250,height),dict(g,mask=valid))
    metrics(f,363,top+23,[('Fracción elegible',num(100*n/total,2)+' %'),
                          ('Superficie excluida',num((total-n)*area,4)+' ha'),
                          ('Resolución de la imagen',' × '.join(num(z,3) for z in g['res'])+' m')],min(48,height/3))
    bottom=top+height+48
    txt(f,34,bottom,'Este y norte de cuadrícula (m)  •  '+g['crs']+'  •  El sombreado indica el área elegible.',7.2,c=muted)
    heading(f,34,bottom+25,'C','Criterios aplicados')
    notes=[]
    if prep.get('auto_zero_applied'):notes.append('Se excluyó el cero simultáneo en todas las bandas activas. Compruebe que el negro no represente una cobertura válida en esta escena.')
    elif cfg.get('manual_nodata') is not None:notes.append(f"NoData manual de {cfg['manual_nodata']:g} en todas las bandas seleccionadas, antes de aplicar la escala.")
    if cfg.get('aoi') or cfg.get('exclude'):notes.append('Se evaluó el centro de cada píxel respecto de los polígonos de inclusión y exclusión.')
    if prep.get('strata_support'):notes.append('Los diseños comparten la huella válida de los estratos.')
    if r['module']==1 and cfg.get('dem'):notes.append('La elevación se remuestreó con interpolación bilineal. El perfil espectral muestra solo las bandas de la imagen.')
    if r['module']==1 and cfg.get('smooth'):notes.append('Se aplicó la media de vecinos válidos en ventanas de 3 × 3 antes de calcular los índices.')
    rare=sum(0<z['area_pct']<1 for z in r['stats'])
    if rare:notes.append(f'Hay {rare} estratos por debajo del 1 % del área elegible. Revise su estabilidad y la cuota de campo.')
    if not notes:notes.append('Se mantuvieron los controles de validez del ráster de entrada.')
    y=bottom+49
    detail=' '.join(notes)
    for line_text in textwrap.wrap(detail,112):
        txt(f,34,y,line_text,8.6,c=ink)
        y+=10.7
    body='El área elegible define la población espacial del diseño. Compruebe su correspondencia con los límites del estudio y la accesibilidad antes de salir al campo.'
    if r.get('soil_error'):
        body='El plan de muestreo se conservó. '+textwrap.shorten(r['soil_error'],width=305,placeholder='…')
    note(f,body,y=max(683,min(y+12,714)))
    pdf.savefig(f,dpi=300)
