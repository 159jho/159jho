# SPDX-License-Identifier: GPL-3.0-or-later
# 2026-12-23. Se retiraron los controles que cargaban archivos de demostración.
"""GeoSampleLab · panel de QGIS, Qt 5 y Qt 6."""
from pathlib import Path
import tempfile
import weakref
from qgis.PyQt.QtCore import Qt, QUrl, pyqtSignal, QTimer
from qgis.PyQt.QtGui import QIcon, QPixmap, QDesktopServices
try:
    from qgis.PyQt.QtGui import QAction
except ImportError:
    from qgis.PyQt.QtWidgets import QAction
from qgis.PyQt.QtWidgets import (QWidget, QLabel, QDockWidget, QVBoxLayout,
    QHBoxLayout, QFormLayout, QSpinBox, QDoubleSpinBox, QCheckBox, QLineEdit, QPushButton,
    QFileDialog, QComboBox, QGroupBox, QProgressBar, QScrollArea, QTabWidget, QDialog,
    QTableWidget, QTableWidgetItem, QHeaderView, QToolButton, QTextBrowser, QMessageBox,
    QAbstractItemView, QGridLayout, QStackedWidget, QSizePolicy)
from qgis.core import QgsApplication, QgsTask, QgsRasterLayer, QgsProject
from .labeling import LabelPage
from .common import METHOD, ROLE, VERSION
from .dialogs import RASTERS as TIF, AreaDialog, choose, calculate
from . import session


HERE=Path(__file__).resolve().parent
NAME='GeoSampleLab'
ALLOC={'hybrid':'Híbrida','proportional':'Proporcional al área','equal':'Equitativa'}
FMT={'gpkg':'GeoPackage (.gpkg)','shp':'Shapefile (.shp)','csv':'CSV con coordenadas',
     'json':'JSON · GeoJSON (.json)','kmz':'KMZ · Google Earth (.kmz)',
     'json_kmz':'JSON + KMZ','gpx':'GPX · navegador GPS','none':'Sin puntos'}
def combo(values):
    c=QComboBox()
    for value,caption in values.items(): c.addItem(str(caption),value)
    c.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    c.setMinimumContentsLength(7)
    c.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
    return c
def integer(v,lo=1,hi=5000):
    s=QSpinBox();s.setRange(lo,hi);s.setValue(v);return s
def real(v=0):
    s=QDoubleSpinBox();s.setRange(0,100000);s.setDecimals(2);s.setValue(v);return s
def label(t=''):
    s=QLabel(t);s.setWordWrap(True);s.setTextFormat(Qt.TextFormat.PlainText)
    s.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    return s
def btn(title,fn,primary=False):
    b=QPushButton(title);b.clicked.connect(lambda checked=False:fn())
    if primary:b.setObjectName('primary')
    return b
def row(*items):
    w=QWidget();l=QHBoxLayout(w);l.setContentsMargins(0,0,0,0);l.setSpacing(5)
    for i in items:l.addWidget(i)
    return w
def form(owner,title):
    g=QGroupBox(title);owner.addWidget(g)
    f=QFormLayout(g);f.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
    f.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
    return f
def fold(layout,title,content):
    b=QToolButton();b.setText(title);b.setCheckable(True);b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    b.setArrowType(Qt.ArrowType.RightArrow);b.setAutoRaise(True)
    layout.addWidget(b);layout.addWidget(content);content.hide()
    b.toggled.connect(content.setVisible)
    b.toggled.connect(lambda on:b.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow))
    return b
def fingerprint(path):
    p=Path(path).resolve();st=p.stat()
    return (str(p),st.st_size,st.st_mtime_ns)
def guess(b):
    for val in [b['description'],b['color']]:
        t=''.join(i for i in val.lower() if i.isalpha())
        for key,v in ROLE.items():
            if t in (key.lower().replace(' ',''),v.lower().replace(' ','')):return key
        if t in ('nearinfrared','infrarrojocercano'):return 'NIR'
    return 'Other'
def remove_private(directory):
    if directory:
        try:directory.cleanup()
        except OSError:return False
    return True

class Worker(QgsTask):
    status=pyqtSignal(str)
    def __init__(self,owner,cfg):
        super().__init__(f'GeoSampleLab · M{cfg["module"]}',QgsTask.Flag.CanCancel)
        self.owner=weakref.ref(owner);self.cfg=cfg;self.tmp=None;self.error=''
        self.value=None;self.last=''
    def update_step(self,p,msg):
        if self.isCanceled(): raise InterruptedError('Proceso cancelado.')
        if p is not None and int(p)!=int(self.progress()):self.setProgress(float(p))
        if msg and msg!=self.last:self.last=msg;self.status.emit(msg)
    def run(self):
        try:
            from .analysis import execute
            self.tmp=tempfile.TemporaryDirectory(prefix='GeoSampleLab_M%d_'%self.cfg['module'])
            self.value=execute(self.cfg,self.tmp.name,self.update_step)
            if fingerprint(self.cfg['input'])!=self.cfg['signature']:
                raise ValueError('El archivo cambió durante el cálculo. Vuelva a abrirlo.')
            return not self.isCanceled()
        except ImportError as ex:
            self.error='Revise NumPy, GDAL y Matplotlib en el entorno Python de QGIS. '+str(ex)
        except Exception as ex:self.error=str(ex) or type(ex).__name__
        return False
    def finished(self,success):
        owner=self.owner()
        try:
            if owner is not None and not owner.disposed:owner.finished(self,success and not self.isCanceled())
        finally:
            remove_private(self.tmp)
            self.tmp=None
            self.value=None
            for tmp in getattr(self,'references',[]):remove_private(tmp)

class Plugin:
    def __init__(self,iface):
        self.iface=iface;self.dock=None
    def initProcessing(self):
        if getattr(self,'provider',None) is None:
            from .provider import Provider
            provider=Provider()
            if QgsApplication.processingRegistry().addProvider(provider):
                self.provider=provider
    def initGui(self):
        self.initProcessing()
        self.action=QAction(QIcon(str(HERE/'icon.png')),NAME,self.iface.mainWindow())
        self.action.triggered.connect(self.show)
        self.iface.addToolBarIcon(self.action);self.iface.addPluginToMenu(NAME,self.action)
    def show(self):
        if self.dock is None:
            self.dock=Dock(self.iface)
            self.iface.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea,self.dock)
        self.dock.show();self.dock.raise_()
    def unload(self):
        if getattr(self,'provider',None) is not None:
            QgsApplication.processingRegistry().removeProvider(self.provider)
            self.provider=None
        if not hasattr(self,'action'):return
        if self.dock is not None:
            self.dock.release();self.iface.removeDockWidget(self.dock);self.dock.deleteLater();self.dock=None
        self.iface.removePluginMenu(NAME,self.action);self.iface.removeToolBarIcon(self.action);self.action.deleteLater()

class Dock(QDockWidget):
    def __init__(self,iface):
        super().__init__('GeoSampleLab  ·  '+VERSION,iface.mainWindow())
        self.iface=iface;self.setObjectName('GeoSampleLabDock')
        self.setAllowedAreas(Qt.DockWidgetArea.RightDockWidgetArea|Qt.DockWidgetArea.LeftDockWidgetArea)
        self.setMinimumWidth(370)
        self.results={1:None,2:None};self.folders={1:None,2:None};self.task=None
        self.disposed=False;self.source=None;self.link=None;self.linkfolder=None
        self.roles=[];self.options={};self.dirty=False
        self.profile=Path(QgsApplication.qgisSettingsDirPath())/'GeoSampleLab'
        self.area={};self.detached=None;self.autosave=None
        self.header_error=''

        self.setStyleSheet('''
          QGroupBox {font-weight:600; margin-top:10px; padding-top:8px;}
          QGroupBox::title {subcontrol-origin:margin;left:8px;}
          QPushButton {padding:5px 6px;}
          QPushButton#primary:enabled {background:#006d67; color:#fff; font-weight:600; border:0; border-radius:4px; padding:8px;}
          QPushButton#primary:hover {background:#025953;}
          QLabel#head {background:#15394b; color:#fff; font-size:14px; padding:8px; font-weight:600;}
        ''')
        body=QWidget();self.setWidget(body);v=QVBoxLayout(body);v.setContentsMargins(7,5,7,5)
        head=label('GeoSampleLab   /   Muestreo espacial');head.setObjectName('head')
        help_btn=btn('Ayuda',self.help);help_btn.setMaximumWidth(83);v.addWidget(row(head,help_btn))
        self.stack=QStackedWidget();v.addWidget(self.stack)
        main=QWidget();self.stack.addWidget(main);l=QVBoxLayout(main);l.setContentsMargins(0,0,0,0)
        self.info=label('Use un ráster local con SRC proyectado en metros y norte arriba.')
        self.bands_btn=btn('Bandas…',self.configure_bands);self.bands_btn.setEnabled(False)
        l.addWidget(row(btn('Abrir ráster…',self.browse),btn('Capa activa',self.from_layer),self.bands_btn))
        l.addWidget(self.info)
        self.area_btn=btn('Área de estudio · NoData y polígonos…',self.set_area)
        self.area_btn.setEnabled(False)
        l.addWidget(self.area_btn)
        self.tabs=QTabWidget();l.addWidget(self.tabs)
        self.status=label('Elija el ortomosaico y revise sus bandas.')
        self.progress=QProgressBar();self.cancel=btn('Cancelar',self.abort)
        self.busy=row(self.progress,self.cancel);v.addWidget(self.status);v.addWidget(self.busy);self.busy.hide()
        self.kind=combo({'digital':'Valores de banda','reflectance':'Reflectancia fraccional confirmada'})
        self.bandtable=QTableWidget(0,3)
        self.bandtable.setHorizontalHeaderLabels(['Banda','Metadatos','Función'])
        self.bandtable.verticalHeader().hide()
        self.bandtable.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.ResizeToContents)
        self.bandtable.horizontalHeader().setSectionResizeMode(1,QHeaderView.ResizeMode.Stretch)
        self.bandtable.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeMode.ResizeToContents)
        self.bandtable.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.banddialog=QDialog(self);self.banddialog.setWindowTitle('Bandas y radiometría')
        dl=QVBoxLayout(self.banddialog);dl.addWidget(label('Compruebe el orden con los metadatos del sensor. Se aplican la escala y el desplazamiento del archivo una única vez. La banda alfa solo define la máscara.'))
        dl.addWidget(self.bandtable);dl.addWidget(self.kind)
        dl.addWidget(label('Seleccione «Excluir» para omitir una banda. Use «Otra» si desconoce su identidad. Confirme reflectancia únicamente tras verificar la calibración.'))
        dl.addWidget(btn('Aplicar a los dos módulos',self.banddialog.accept,True))
        self.banddialog.resize(585,415)
        editor=QWidget();ed=QVBoxLayout(editor);self.labels=LabelPage(iface,editor)
        ed.addWidget(btn('‹  Volver al módulo 1',self.return_main))
        ed.addWidget(row(btn('Guardar copia…',self.save_labels),btn('Exportar puntos…',self.export_labels)))
        ed.addWidget(self.labels)
        self.labels.labelsChanged.connect(self.edited);self.stack.addWidget(editor)
        self.make_page(1);self.make_page(2)
        if self.header_error:self.status.setText(self.header_error)
        self.method.currentIndexChanged.connect(self.controls)
        self.compare.toggled.connect(self.controls);self.per.valueChanged.connect(self.controls)
        self.use_depth.toggled.connect(self.controls);self.controls();self.available()
    def make_page(self,m):
        sc=QScrollArea();sc.setWidgetResizable(True);sc.setFrameShape(QScrollArea.Shape.NoFrame)
        page=QWidget();sc.setWidget(page);v=QVBoxLayout(page);v.setContentsMargins(7,8,7,8)
        self.tabs.addTab(sc,'1  ·  Estratos' if m==1 else '2  ·  Suelos')
        o=self.options[m]={'scroll':sc,'header':{}}
        try:o['header']=session.load_header(self.profile/f'cabecera{m}.json')
        except Exception as e:self.header_error='No se pudo recuperar el encabezado. '+str(e)
        if m==1:
            f=form(v,'Clasificación espectral')
            self.k=combo({0:'Explorar · silueta',**{i:f'{i} grupos' for i in range(2,65)}})
            self.kmax=integer(7,2,64);self.k.currentIndexChanged.connect(lambda:self.kmax.setEnabled(self.k.currentData()==0))
            self.k.setCurrentIndex(self.k.findData(4))
            self.k.setToolTip('K = 4 es un punto de partida. Revise el área de los estratos minoritarios y la evidencia de campo.')
            f.addRow('Grupos (K)',self.k);f.addRow('K máximo',self.kmax)
            self.ix={};w=QWidget();grid=QGridLayout(w);grid.setContentsMargins(0,0,0,0)
            for j,name in enumerate(['NDVI','NDRE','GNDVI','NDWI','NGRDI','VARI','ExG']):
                self.ix[name]=QCheckBox(name);grid.addWidget(self.ix[name],j//3,j%3)
            f.addRow(label('Índices opcionales según las bandas identificadas'));f.addRow(w)
            terrain=QWidget()
            ft=QFormLayout(terrain)
            ft.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            self.dem=QLineEdit()
            self.dem.setClearButtonEnabled(True)
            self.dem.setPlaceholderText('Elevación · opcional')
            ft.addRow('DEM',row(self.dem,btn('…',lambda:choose(self,self.dem))))
            ft.addRow(label('La elevación se alinea con interpolación bilineal. El análisis se limita al área común.'))
            self.smooth=QCheckBox('Media local de 3 × 3 antes del ajuste')
            ft.addRow(self.smooth)
            fold(v,'Relieve y suavizado',terrain)
            f=form(v,'Puntos candidatos por estrato')
        else:
            f=form(v,'Diseño de campo')
            self.method=combo(METHOD);f.addRow('Método',self.method)
            self.compare=QCheckBox('Comparar diseños en el mismo PDF');f.addRow(self.compare)
            self.strata=combo({'auto':'Vincular con M1','external':'Mapa externo','none':'Sin estratos'})
            self.strata.currentIndexChanged.connect(self.controls)
            f.addRow('Estratos',self.strata)
            self.ext=QLineEdit();self.ext.setPlaceholderText('GeoTIFF de una banda')
            self.extrow=row(self.ext,btn('…',self.pick_strata));f.addRow(self.extrow)
            self.linkstate=label();f.addRow(self.linkstate)
        o['n']=integer(96 if m==1 else 120,2 if m==1 else 1)
        o['allocation']=combo(ALLOC);o['dist']=real()
        f.addRow('Total de puntos' if m==1 else 'Sitios solicitados',o['n'])
        f.addRow(btn('Calcular tamaño para una proporción…',lambda:calculate(self,o)))
        f.addRow('Asignación',o['allocation']);f.addRow('Distancia mínima (m)',o['dist'])
        if m==2:
            o['dist'].setToolTip('Solo en los diseños aleatorios. En las mallas la separación depende del paso.')
            w=QWidget();t=QFormLayout(w);t.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
            self.per=integer(1,1,50);self.radius=real(3)
            self.use_depth=QCheckBox('Indicar profundidad (cm)');self.top=real(0);self.bottom=real(20)
            t.addRow('Tomas por sitio',self.per);t.addRow('Radio (m)',self.radius)
            t.addRow(label('Una toma por sitio genera un plan individual. Para compuestas, el total incluye el centro.'))
            t.addRow(self.use_depth);t.addRow('Desde / hasta',row(self.top,self.bottom))
            t.addRow(label('Anexo opcional. CSV con id, x, y y una variable medida por sitio. Use el SRC del ráster y una sola profundidad y campaña.'))
            self.csv=QLineEdit();self.csv.setClearButtonEnabled(True);self.csv.setPlaceholderText('Sin mediciones')
            t.addRow(row(self.csv,btn('CSV…',self.pick_soil)))
            self.variable=QLineEdit('ph');self.unit=QLineEdit()
            self.variable.setMaxLength(48);self.unit.setMaxLength(24)
            self.unit.setPlaceholderText('p. ej., g/kg')
            t.addRow('Columna',self.variable);t.addRow('Unidad',self.unit)
            self.soil_map=QCheckBox('Calcular kriging si la validación lo respalda')
            t.addRow(self.soil_map)
            self.soil_fold=fold(v,'Tomas, profundidad y análisis del suelo',w)
        w=QWidget();t=QFormLayout(w);t.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        o['seed']=integer(42,0,2147480000);o['block']=combo({j:str(j)+' × '+str(j) for j in (128,256,512,1024,2048)})
        o['block'].setCurrentIndex(2);t.addRow('Semilla',o['seed']);t.addRow('Bloque (px)',o['block'])
        if m==1:
            self.train=integer(25000,100,250000);t.addRow('Píxeles de ajuste y prueba',self.train)
            t.addRow(label('El tamaño de bloque regula la memoria de lectura. Mantenga la semilla para repetir la selección.'))
        fold(v,'Parámetros de cálculo',w)
        o['edit_header']=btn('Encabezado del informe…',lambda:self.edit_header(m))
        if o['header']:o['edit_header'].setText('Encabezado guardado · Editar…')
        v.addWidget(o['edit_header'])
        if m==1:v.addWidget(btn('Reabrir etiquetas · sesión, GPKG o SHP…',self.reopen_labels))
        o['run']=btn('Generar puntos e informe' if m==1 else 'Generar plan e informe',lambda:self.start(m),True)
        v.addWidget(o['run'])
        o['summary']=label();v.addWidget(o['summary']);o['summary'].hide()
        o['out']=g=QGroupBox('Producto final');vl=QVBoxLayout(g)
        preview=btn('Ver informe',lambda:self.preview(m))
        if m==1:
            vl.addWidget(row(preview,btn('Etiquetar puntos',self.open_labels)))
            vl.addWidget(btn('Usar los estratos en el módulo 2  ›',self.goto_soil))
        else:vl.addWidget(preview)
        vl.addWidget(btn('Editar encabezado…',lambda:self.edit_header(m)))
        o['fmt']=combo(FMT);vl.addWidget(row(QLabel('Puntos'),o['fmt']))
        o['pdf']=QCheckBox('Informe científico en PDF');o['pdf'].setChecked(True);vl.addWidget(o['pdf'])
        if m==1:
            self.ras=QCheckBox('Guardar mapa de estratos (.tif)');vl.addWidget(self.ras)
            self.split=QCheckBox('Un archivo de puntos por estrato');vl.addWidget(self.split)
            vl.addWidget(label('Los estratos seguirán disponibles en M2 hasta cerrar. Guarde el mapa para otro día.'))
            o['fmt'].currentIndexChanged.connect(lambda:self.split.setEnabled(o['fmt'].currentData()!='none'))
        else:
            self.export_soil=QCheckBox('Predicción y error estándar (.tif)')
            vl.addWidget(self.export_soil);self.export_soil.hide()
        o['trace']=QCheckBox('Parámetros JSON y tabla de estratos CSV')
        vl.addWidget(o['trace'])
        vl.addWidget(label('La entrega incluye solo los productos elegidos. Se crea una carpeta nueva.'))
        vl.addWidget(btn('Exportar producto final…',lambda:self.export_result(m),True))
        vl.addWidget(btn('Descartar esta ejecución',lambda:self.discard(m)))
        g.hide();v.addWidget(g)
        o['open']=btn('Abrir carpeta del producto final',lambda:QDesktopServices.openUrl(QUrl.fromLocalFile(o['dest'])))
        o['open'].hide();v.addWidget(o['open'])
        o['layers']=btn('Añadir producto al mapa',lambda:self.add_layers(m))
        v.addWidget(o['layers']);o['layers'].hide();v.addStretch(1)
    def warning(self,text):
        QMessageBox.warning(self,NAME,str(text))
    def available(self,*_):
        from .engine import available_indices
        ix=available_indices([c.currentData() for c in self.roles])
        for key,c in self.ix.items():
            if key not in ix:c.setChecked(False)
            c.setEnabled(key in ix)
    def controls(self,*_):
        strat=self.method.currentData().startswith('strat'); use=strat or self.compare.isChecked()
        self.strata.setEnabled(use);external=self.strata.currentData()=='external'
        self.extrow.setVisible(use and external)
        self.options[2]['allocation'].setEnabled(strat or (use and self.strata.currentData()!='none'))
        self.options[2]['dist'].setEnabled('systematic' not in self.method.currentData() or self.compare.isChecked())
        self.radius.setEnabled(self.per.value()>1)
        for w in (self.top,self.bottom):w.setEnabled(self.use_depth.isChecked())
        if use and external:msg='Use enteros positivos sobre la misma cuadrícula. El 0 queda fuera.'
        elif use and self.strata.currentData()=='auto' and self.link:
            msg='Estratos de M1 · '+self.link['label']
        elif strat:msg='Genere los estratos en M1 o seleccione un mapa externo.'
        else:msg='Sin estratos se comparan los diseños aleatorio y sistemático.' if use else 'Se utiliza la máscara del ortomosaico.'
        if 'systematic' in self.method.currentData():msg+=' La malla determina la distancia en los diseños sistemáticos.'
        self.linkstate.setText(msg)
    def configure_bands(self):
        if not self.source:return
        before=[c.currentIndex() for c in self.roles];kind=self.kind.currentIndex()
        selected=[k for k,c in self.ix.items() if c.isChecked()]
        if not self.banddialog.exec():
            for c,i in zip(self.roles,before):c.setCurrentIndex(i)
            self.kind.setCurrentIndex(kind)
            for k in selected:self.ix[k].setChecked(True)
        elif before!=[c.currentIndex() for c in self.roles] or kind!=self.kind.currentIndex():
            self.status.setText('Bandas actualizadas. Los resultados previos corresponden a los parámetros de su ejecución.')
    def browse(self):
        path=QFileDialog.getOpenFileName(self,'Seleccionar ortomosaico','',TIF)[0]
        if path and self.load_file(path):self.configure_bands()
    def from_layer(self):
        layer=self.iface.activeLayer()
        if not isinstance(layer,QgsRasterLayer):return self.warning('Seleccione un ráster local en el panel de capas.')
        if self.load_file(layer.source().split('|')[0]):self.configure_bands()
    def pick_strata(self):
        p=QFileDialog.getOpenFileName(self,'Seleccionar mapa de estratos','',TIF)[0]
        if p:self.ext.setText(p)
    def pick_soil(self):
        p=QFileDialog.getOpenFileName(self,'Mediciones del suelo','', 'CSV (*.csv *.CSV)')[0]
        if p:self.csv.setText(p)
    def consent(self,m):
        if not self.results[m]:return True
        return QMessageBox.question(self,NAME,f'Hay resultados de M{m} sin exportar. ¿Descartar la ejecución? Las copias de etiquetas ya guardadas se conservan.',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes
    def load_file(self,path):
        if self.task:return False
        try:
            from .raster import Raster
            source=fingerprint(path)
            with Raster(source[0]) as ds:
                if not ds.projected or abs(ds.unit_factor-1)>1e-6 or ds.gt[2] or ds.gt[4] or ds.gt[1]<=0 or ds.gt[5]>=0:
                    raise ValueError('Reproyecte a un SRC en metros con el norte arriba y sin rotación.')
                if ds.ds.GetDriver().ShortName not in ('GTiff','VRT','HFA','JP2OpenJPEG','ENVI','EHdr','AAIGrid'):
                    raise ValueError('Use GeoTIFF, VRT, IMG, JP2, ENVI, BIL o ASCII Grid local con georreferenciación.')
                data=ds.info();alpha=ds.alpha;demo=ds.ds.GetMetadataItem('GSL_DEMO')=='YES'
        except Exception as e:self.warning(e);return False
        if not all(self.consent(m) for m in (1,2)):return False
        for m in (1,2):self.clear(m)
        self.unlink();self.source=source;self.ext.clear();self.csv.clear();self.strata.setCurrentIndex(0)
        self.area={'auto_zero':True};self.area_btn.setEnabled(True)
        self.area_btn.setText('Área · fondo negro automático y polígonos…')
        self.dem.clear();self.smooth.setChecked(False);self.variable.setText('ph');self.unit.clear()
        self.soil_map.setChecked(False)
        self.roles=[];self.bandtable.setRowCount(0);self.bandtable.setRowCount(data['count'])
        for j,b in enumerate(data['bands']):
            i=j+1;c=combo(ROLE);c.setMinimumContentsLength(13)
            c.setCurrentIndex(c.findData('Exclude' if i in alpha else guess(b)))
            c.setEnabled(i not in alpha);self.roles.append(c)
            text=(b['description'] or b['color'])+' · '+b['dtype']+f" · ×{b['scale']:g} + {b['offset']:g}"
            self.bandtable.setItem(j,0,QTableWidgetItem(str(i)));self.bandtable.setItem(j,1,QTableWidgetItem(text))
            self.bandtable.setCellWidget(j,2,c);c.currentIndexChanged.connect(self.available)
        self.kind.setCurrentIndex(0);self.bands_btn.setEnabled(True)
        for w in self.ix.values():w.setChecked(False)
        self.available();self.controls()
        self.info.setText(('SIMULACIÓN  ·  ' if demo else '')+Path(source[0]).name+f"\n{data['width']} × {data['height']} px  ·  {data['count']} bandas  ·  {data['resolution_x']:.5g} × {data['resolution_y']:.5g} m")
        self.info.setToolTip(source[0])
        self.status.setText('Revise las bandas y el área válida antes de calcular.')
        return True
    def set_area(self):
        d=AreaDialog(self,self.area)
        if d.exec():
            self.area=d.values
            nd=self.area.get('manual_nodata')
            hints=[('NoData '+str(nd)) if nd is not None else ('fondo automático' if self.area['auto_zero'] else 'máscara nativa')]
            if self.area.get('aoi'):hints.append('AOI')
            if self.area.get('exclude'):hints.append('exclusión')
            self.area_btn.setText('Área · '+' + '.join(hints)+'…')
            self.status.setText('Área actualizada. Vuelva a generar los módulos para aplicarla.')
        d.deleteLater()
    def config(self,m):
        if not self.source:raise ValueError('Abra un ortomosaico local o seleccione la capa ráster activa.')
        if fingerprint(self.source[0])!=self.source:raise ValueError('El archivo cambió. Vuelva a abrirlo.')
        rows=[(i+1,c.currentData()) for i,c in enumerate(self.roles) if c.currentData()!='Exclude']
        if not rows or len(rows)>12:raise ValueError('Seleccione de 1 a 12 bandas activas.')
        bands,roles=map(list,zip(*rows))
        o=self.options[m]
        cfg=dict(module=m,input=self.source[0],signature=self.source,bands=bands,roles=roles,
                 points=o['n'].value(),seed=o['seed'].value(),allocation=o['allocation'].currentData(),
                 min_distance=o['dist'].value() if o['dist'].isEnabled() else 0,
                 block=o['block'].currentData(),preview=True,header=dict(o['header']))
        cfg.update(self.area)
        if o.get('sample_size',{}).get('n')==cfg['points']:cfg['sample_size']=o['sample_size']
        if m==1:
            if self.kind.currentData()=='reflectance' and any(x in roles for x in ['Thermal','Panchromatic','Other']):
                raise ValueError('Para el perfil de reflectancia identifique y seleccione solo bandas ópticas calibradas.')
            cfg.update(value_kind=self.kind.currentData(),k=self.k.currentData(),kmax=self.kmax.value(),
                       train_pixels=self.train.value(),smooth=self.smooth.isChecked(),
                       dem=self.dem.text().strip() or None,indices=[k for k,c in self.ix.items() if c.isChecked()])
        else:
            method=self.method.currentData();comp=self.compare.isChecked();st=None
            if comp or method.startswith('strat'):
                mode=self.strata.currentData()
                if mode=='auto' and self.link:
                    if self.source!=self.link['source'] or bands!=self.link['bands'] or roles!=self.link['roles']:
                        raise ValueError('Las bandas o la fuente difieren de M1. Restablezca la selección o regenere los estratos.')
                    if any(self.area.get(k)!=v for k,v in self.link['area'].items()):
                        raise ValueError('El área cambió. Regenere M1 para vincular el nuevo dominio.')
                    cfg['m1_summary']=self.link['summary']
                    st=self.link['path']
                    if fingerprint(st)!=self.link['signature']:raise ValueError('El mapa enlazado cambió. Revise los estratos.')
                if mode=='external':
                    st=self.ext.text().strip()
                    if not st or not Path(st).is_file():raise ValueError('Seleccione el GeoTIFF de estratos.')
            if method.startswith('strat') and not st:raise ValueError('Para estratificar, use M1 o elija un mapa de estratos externo.')
            cfg.update(method=method,compare=comp,strata_path=st,per_site=self.per.value(),radius=self.radius.value(),
                       depth_from=self.top.value() if self.use_depth.isChecked() else None,
                       depth_to=self.bottom.value() if self.use_depth.isChecked() else None,
                       soil_file=self.csv.text().strip() or None,soil_variable=self.variable.text().strip() or 'ph',
                       soil_unit=self.unit.text().strip(),soil_map=self.soil_map.isChecked())
        return cfg
    def start(self,m):
        if self.task:return
        try:cfg=self.config(m)
        except Exception as e:return self.warning(e)
        if not self.consent(m):return
        self.task=Worker(self,cfg);self.task.progressChanged.connect(self.onprogress)
        self.task.status.connect(self.status.setText);self.progress.setValue(0);self.busy.show()
        self.stack.setEnabled(False);self.status.setText('Preparando ejecución…')
        QgsApplication.taskManager().addTask(self.task)
    def onprogress(self,p):self.progress.setValue(int(p))
    def abort(self):
        if self.task:self.task.cancel();self.status.setText('Cancelando al terminar la operación en curso…')
    def finished(self,task,success):
        self.task=None;self.busy.hide();self.stack.setEnabled(True)
        if not success:
            self.status.setText('Cancelado.' if task.isCanceled() else 'No se generó la nueva ejecución.')
            if not task.isCanceled():self.warning(task.error)
            return
        r=task.value;m=r['module'];o=self.options[m]
        self.clear(m)
        self.folders[m]=task.tmp;task.tmp=None;self.results[m]=r
        if m==1:
            self.unlink()
            self.setlink(r['raster'],r,'ejecución actual')
            self.detached=None;self.autosave=None
            self.labels.load_points(r['points'],r['wkt']);self.dirty=False
            desc=f"{len(r['stats'])} estratos"
        else:
            desc=METHOD[r['method']]
            self.export_soil.setChecked(False)
            self.export_soil.setVisible(bool(r.get('soil',{}).get('map')))
        lines=[f"Resultado de M{m}  ·  {desc}",f"{len(r['points'])} de {r['cfg']['points']} sitios  ·  {sum(z['area_ha'] for z in r['stats']):.3f} ha"]
        if 'subpoints' in r:lines.append(f"{len(r['subpoints'])} tomas vinculadas a los sitios.")
        if r.get('warnings'):lines.extend(r['warnings'][:3])
        o['summary'].setToolTip('\n'.join(r.get('warnings',[])))
        o['summary'].setText('\n'.join(lines));o['summary'].show();o['out'].show();o['open'].hide()
        QTimer.singleShot(0,lambda:self.scroll_end(m))
        self.status.setText('El informe y la exportación corresponden al último cálculo. Vuelva a generar si modifica parámetros.')
    def scroll_end(self,m):
        if self.disposed:return
        scroll=self.options[m]['scroll'].verticalScrollBar()
        scroll.setValue(scroll.maximum())
    def setlink(self,path,r,caption):
        from .trace import summary
        cfg=r['cfg']
        self.link=dict(source=cfg['signature'],bands=cfg.get('source_bands',cfg['bands']),
                       roles=cfg.get('source_roles',cfg['roles']),area={k:cfg.get(k) for k in ('aoi','exclude','auto_zero','manual_nodata')},summary=summary(r),
                       label=caption,path=str(path),signature=fingerprint(path))
        self.controls()
    def unlink(self):
        self.link=None;remove_private(self.linkfolder);self.linkfolder=None
        self.controls()
    def goto_soil(self):
        self.strata.setCurrentIndex(0)
        if not self.method.currentData().startswith('strat'):self.method.setCurrentIndex(1)
        self.tabs.setCurrentIndex(1)
        self.status.setText('Compruebe el método y la cantidad de sitios antes de generar M2.')
    def open_labels(self):
        if not self.results[1]:return
        self.detached=None
        self.stack.setCurrentIndex(1);self.status.setText('Mapa de QGIS · utilice el ortomosaico o una referencia para verificar el punto.')
    def label_result(self):
        return self.detached or self.results[1]
    def edited(self):
        from uuid import uuid4
        if self.detached is None:self.dirty=True
        try:
            if self.autosave is None:
                self.autosave=self.profile/'etiquetas'/('M1_'+uuid4().hex[:16]+'.gsl.json')
            session.checkpoint(self.autosave,self.label_result())
            self.labels.feedback.setText('Etiqueta guardada en el perfil local. Puede reabrir esta sesión desde M1.')
            self.labels.feedback.setToolTip(str(self.autosave))
        except Exception as e:
            self.labels.feedback.setText('Cambio solo en memoria. Use «Guardar copia» antes de salir.')
            self.warning('No se pudo guardar la sesión. '+str(e))
    def save_labels(self):
        if not self.labels.confirm_leave():return
        path=QFileDialog.getSaveFileName(self,'Guardar sesión para reanudar','Etiquetas_M1.gsl.json','Sesión (*.gsl.json)')[0]
        if path:
            try:
                if not path.lower().endswith('.gsl.json'):path+='.gsl.json'
                if Path(path).exists():raise ValueError('Elija un nombre nuevo para conservar la copia anterior.')
                session.checkpoint(path,self.label_result())
                self.status.setText('Sesión guardada en '+path)
            except Exception as e:self.warning(e)
    def export_labels(self):
        if not self.labels.confirm_leave():return
        folder=QFileDialog.getExistingDirectory(self,'Exportar puntos etiquetados en GeoPackage')
        if folder:
            try:
                from .delivery import deliver
                out=deliver(self.label_result(),folder,fmt='gpkg',include_pdf=False)
                self.status.setText('Puntos guardados en '+str(out))
            except Exception as e:self.warning(e)
    def reopen_labels(self):
        directory=self.profile/'etiquetas'
        p=QFileDialog.getOpenFileName(self,'Reabrir puntos para continuar el etiquetado',str(directory) if directory.exists() else '',
                                      'Etiquetas M1 (*.gsl.json *.gpkg *.shp)')[0]
        if not p:return
        try:
            r=session.restore(p)
            if not self.labels.load_points(r['points'],r['wkt']):return
            self.detached=r
            self.autosave=None
            self.stack.setCurrentIndex(1)
            self.status.setText('Edición independiente · '+Path(p).name+' · El original se conserva.')
        except Exception as e:self.warning(e)
    def return_main(self):
        if self.labels.confirm_leave():
            self.labels.clear_marker();self.stack.setCurrentIndex(0)
            self.status.setText('Las etiquetas guardadas se recuperan desde «Reabrir etiquetas».')
            if self.detached is not None:
                self.detached=None
                self.autosave=None
                active=self.results[1] or {}
                self.labels.load_points(active.get('points',[]),active.get('wkt'))
    def edit_header(self,m):
        if self.task:return
        try:
            from .header_dialog import HeaderDialog
            dialog=HeaderDialog(self,m,self.options[m]['header'])
        except Exception as e:
            return self.warning(e)
        if dialog.exec():
            for i in ((1,2) if dialog.both.isChecked() else (m,)):
                self.options[i]['header']=dict(dialog.values)
                try:session.store_header(self.profile/f'cabecera{i}.json',dialog.values if dialog.remember.isChecked() else {})
                except Exception as e:self.warning('El encabezado solo está disponible en esta sesión. '+str(e))
                self.options[i]['edit_header'].setText('Encabezado del informe…' if not any(dialog.values.values()) else 'Encabezado del informe · Editar…')
            self.status.setText('Encabezado actualizado. Revíselo en «Ver informe» antes de exportar.')
        dialog.deleteLater()
    def refresh(self,m):
        r=self.results[m]
        header=dict(self.options[m]['header'])
        if (m==1 and self.dirty) or header!=r['cfg'].get('header',{}):
            from .reports import build_pdf
            # Renderizar en un temporal y reemplazar solo después de concluir el PDF.
            # Protege el último informe si falla una edición.
            temp_result=dict(r,cfg=dict(r['cfg'],header=header))
            target=Path(r['pdf'])
            with tempfile.TemporaryDirectory(dir=str(target.parent),prefix='vista_') as tmp:
                new_pdf=Path(tmp)/target.name
                build_pdf(temp_result,new_pdf)
                for img in Path(tmp).glob('vista_*.png'):img.replace(target.parent/img.name)
                new_pdf.replace(target)
            r['cfg']['header']=header
            if m==1:self.dirty=False
    def preview(self,m):
        try:
            self.refresh(m)
            paths=sorted(Path(self.results[m]['pdf']).parent.glob('vista_*.png'))
            if not paths:raise ValueError('No se encontraron las páginas de previsualización.')
            w=QDialog(self);w.setWindowTitle(f'Informe M{m} · Vista previa');l=QVBoxLayout(w)
            tabs=QTabWidget();l.addWidget(tabs);pix=[]
            for j,path in enumerate(paths):
                sc=QScrollArea();sc.setAlignment(Qt.AlignmentFlag.AlignHCenter|Qt.AlignmentFlag.AlignTop);lbl=QLabel()
                img=QPixmap(str(path));pix.append((sc,lbl,img));sc.setWidget(lbl);tabs.addTab(sc,f'Página {j+1}')
            def scale(width):
                for sc,lbl,img in pix:
                    dest=width or max(300,tabs.width()-35)
                    lbl.setPixmap(img.scaledToWidth(dest,Qt.TransformationMode.SmoothTransformation));lbl.adjustSize()
            l.addWidget(row(btn('Ajustar al ancho',lambda:scale(0)),btn('Ampliar',lambda:scale(1200)),btn('Cerrar',w.accept)))
            w.resize(780,840);QTimer.singleShot(0,lambda:scale(0));w.exec();w.deleteLater()
        except Exception as e:self.warning(e)
    def export_result(self,m):
        if self.task or not self.results[m]:return
        r=self.results[m];o=self.options[m];fmt=o['fmt'].currentData()
        raster=(m==1 and self.ras.isChecked());keep=m==1 and not raster
        if m==1 and fmt=='none' and any(p.get('label_stat')!='pending' for p in r['points']):
            if QMessageBox.question(self,NAME,'Esta entrega no incluirá etiquetas porque se omitieron los puntos. ¿Continuar?',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        folder=QFileDialog.getExistingDirectory(self,'Carpeta para el producto final')
        if not folder:return
        try:
            from .delivery import deliver
            if o['pdf'].isChecked():self.refresh(m)
            dest=deliver(r,folder,fmt,o['pdf'].isChecked(),raster,m==1 and self.split.isChecked() and fmt!='none',
                         trace=o['trace'].isChecked(),soil_map=m==2 and self.export_soil.isChecked())
        except Exception as e:return self.warning(e)
        if m==1:
            self.unlink()
            try:
                if raster:self.setlink(dest/'Estratos_M1.tif',r,'GeoTIFF exportado')
                if keep:
                    self.linkfolder=tempfile.TemporaryDirectory(prefix='GeoSampleLab_enlace_')
                    target=Path(self.linkfolder.name)/'estratos.tif'
                    Path(r['raster']).replace(target)
                    self.setlink(target,r,'temporal hasta cerrar')
            except OSError as e:self.unlink();self.warning('Producto exportado. No se pudo mantener el vínculo con M2. '+str(e))
        self.clear(m,preserve_link=True)
        o['dest']=str(dest);o['summary'].setText('Producto exportado\n'+str(dest));o['summary'].show();o['open'].show()
        o['layers'].setEnabled(True);o['layers'].setVisible(fmt!='none' or raster or (m==2 and self.export_soil.isChecked()))
        o['paths']=[p for p in dest.iterdir() if p.suffix.lower() in ('.shp','.gpkg','.csv','.tif','.json','.kmz','.gpx')
                    and not p.name.startswith(('Parametros_','Estratos_M1.csv','Estratos_M2.csv'))
                    and not (fmt=='json_kmz' and p.suffix.lower()=='.kmz')]
        o['aliases']={f'f{i:02d}':v for i,v in enumerate(r.get('features',[]),1)}
        o['wkt']=r['wkt'];o['groups']=[int(z['cluster_id']) for z in r['stats']]
        QTimer.singleShot(0,lambda:self.scroll_end(m))
        self.status.setText('Exportación verificada. '+('Mapa de M1 disponible para M2.' if self.link else 'Listo para una nueva ejecución.'))
    def add_layers(self,m):
        from qgis.core import (QgsVectorLayer,QgsPalettedRasterRenderer,QgsCoordinateReferenceSystem,
                               QgsCategorizedSymbolRenderer,QgsRendererCategory,QgsMarkerSymbol)
        from qgis.PyQt.QtGui import QColor
        from .reports import color,group
        o=self.options[m];layers=[]
        try:
            for path in sorted(o['paths'],key=lambda p:p.suffix!='.tif'):
                if not path.is_file():raise ValueError('No se localiza '+path.name)
                if path.suffix=='.tif':
                    layer=QgsRasterLayer(str(path),path.stem)
                    if layer.isValid() and path.name=='Estratos_M1.tif':
                        values=[QgsPalettedRasterRenderer.Class(j,QColor(color(j)),group(j)) for j in o['groups']]
                        layer.setRenderer(QgsPalettedRasterRenderer(layer.dataProvider(),1,values))
                else:
                    if path.suffix=='.csv':
                        crs=QgsCoordinateReferenceSystem();crs.createFromWkt(o['wkt'])
                        url=QUrl.fromLocalFile(str(path)).toString(QUrl.ComponentFormattingOption.FullyEncoded)
                        url+='?type=csv&delimiter=,&xField=x_coord&yField=y_coord&detectTypes=yes&encoding=UTF-8'
                        if crs.authid():url+='&crs='+crs.authid()
                        layer=QgsVectorLayer(url,path.stem,'delimitedtext')
                        if not layer.isValid():
                            layer=QgsVectorLayer(str(path)+'|option:X_POSSIBLE_NAMES=x_coord|option:Y_POSSIBLE_NAMES=y_coord|option:AUTODETECT_TYPE=YES',path.stem,'ogr')
                        layer.setCrs(crs)
                    elif path.suffix=='.gpx':
                        layer=QgsVectorLayer(str(path)+'|layername=waypoints',path.stem,'ogr')
                    elif path.suffix=='.kmz':
                        layer=QgsVectorLayer(str(path),path.stem,'ogr')
                        if not layer.isValid():
                            layer=QgsVectorLayer('/vsizip/'+path.resolve().as_posix()+'/doc.kml',path.stem,'ogr')
                    else:layer=QgsVectorLayer(str(path),path.stem,'ogr')
                    if layer.isValid() and 'cluster_id' in layer.fields().names():
                        for name,alias in o['aliases'].items():
                            index=layer.fields().indexFromName(name)
                            if index>=0:layer.setFieldAlias(index,alias)
                        categories=[]
                        for j in o['groups']:
                            symbol=QgsMarkerSymbol.createSimple({'name':'circle','size':'2.6','color':color(j) if j else '#12354A','outline_color':'#FFFFFF','outline_width':'0.26'})
                            categories.append(QgsRendererCategory(j,symbol,group(j)))
                        layer.setRenderer(QgsCategorizedSymbolRenderer('cluster_id',categories))
                if not layer.isValid():raise ValueError('QGIS no pudo cargar '+path.name)
                layers.append(layer)
            for layer in layers:QgsProject.instance().addMapLayer(layer)
            o['layers'].setEnabled(False);self.status.setText('Se añadieron al proyecto las capas elegidas.')
        except Exception as e:self.warning(e)
    def clear(self,m,preserve_link=False):
        if m==1:
            self.labels.clear_marker();self.labels.load_points([],None);self.dirty=False
            self.detached=None;self.autosave=None
            if not preserve_link:self.unlink()
        self.results[m]=None
        if not remove_private(self.folders[m]):self.warning('El sistema mantiene un temporal bloqueado. Cierre las aplicaciones que lo estén usando.')
        self.folders[m]=None
        for k in ('out','open','summary','layers'):self.options[m][k].hide()
    def discard(self,m):
        if self.consent(m):
            self.clear(m);self.status.setText('Ejecución descartada. Los productos ya exportados se conservan.')
    def help(self):
        w=QDialog(self);w.setWindowTitle('GeoSampleLab · Guía de uso y referencias')
        v=QVBoxLayout(w);b=QTextBrowser();b.setOpenExternalLinks(True)
        b.setHtml((HERE/'help_es.html').read_text(encoding='utf8').replace('{{VERSION}}',VERSION));v.addWidget(b)
        v.addWidget(btn('Cerrar',w.accept));w.resize(710,710);w.exec();w.deleteLater()
    def closeEvent(self,event):
        if self.disposed:return super().closeEvent(event)
        if self.task:
            self.abort();event.ignore();return
        if not self.labels.confirm_leave() or not all(self.consent(m) for m in (1,2)):event.ignore();return
        self.stack.setCurrentIndex(0)
        for m in (1,2):self.clear(m)
        self.status.setText('Sesión cerrada. Los temporales se retiraron.')
        super().closeEvent(event)
    def release(self):
        self.disposed=True
        if self.task:
            self.task.cancel()
            # Las carpetas que usa el trabajador quedan vivas hasta su terminación.
            self.task.references=[self.folders[1],self.folders[2],self.linkfolder]
        else:
            for tmp in [self.folders[1],self.folders[2],self.linkfolder]:remove_private(tmp)
        self.labels.clear_marker();self.folders={1:None,2:None};self.linkfolder=None
