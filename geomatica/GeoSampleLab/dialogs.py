# SPDX-License-Identifier: GPL-3.0-or-later
"""Controles compartidos por los módulos del panel."""
import math
from pathlib import Path
from qgis.PyQt.QtWidgets import (QDialog,QFormLayout,QCheckBox,QLineEdit,QFileDialog,QPushButton,
                                 QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QSpinBox,QDoubleSpinBox,
                                 QMessageBox,QInputDialog)
from .common import sample_size
RASTERS='Ráster local (*.tif *.tiff *.TIF *.TIFF *.vrt *.VRT *.img *.IMG *.jp2 *.JP2 *.bil *.dat *.asc)'
VECTORS='Polígonos (*.gpkg *.shp *.geojson *.json *.GPKG *.SHP)'

def choose(parent,field,vector=False):
    path=QFileDialog.getOpenFileName(parent,'Polígonos' if vector else 'Modelo de elevación','',VECTORS if vector else RASTERS)[0]
    if not path:return
    if vector and Path(path).suffix.lower()=='.gpkg':
        from osgeo import ogr
        ds=ogr.Open(path,0)
        if ds and ds.GetLayerCount()>1:
            names=[ds.GetLayer(i).GetName() for i in range(ds.GetLayerCount())]
            name,ok=QInputDialog.getItem(parent,'GeoPackage','Capa de polígonos',names,0,False)
            if not ok:return
            path+='|layername='+name
    field.setText(path)

class AreaDialog(QDialog):
    def __init__(self,parent,values):
        super().__init__(parent)
        self.resize(495,325)
        self.setWindowTitle('Área de estudio · Ambos módulos')
        body=QVBoxLayout(self)
        form=QFormLayout()
        body.addLayout(form)
        self.fields={}
        for key,title in (('aoi','Incluir'),('exclude','Excluir')):
            field=QLineEdit(values.get(key) or '')
            field.setClearButtonEnabled(True)
            field.setPlaceholderText('Opcional · GPKG, SHP o GeoJSON')
            button=QPushButton('Elegir…')
            button.clicked.connect(lambda _,f=field:choose(self,f,True))
            row=QHBoxLayout()
            row.addWidget(field)
            row.addWidget(button)
            form.addRow(title,row)
            self.fields[key]=field
        auto=QCheckBox('Excluir el fondo negro en imágenes sin máscara')
        auto.setChecked(values.get('auto_zero',True))
        form.addRow(auto)
        nd=QLineEdit()
        nd.setPlaceholderText('Opcional · p. ej., 0 o -9999')
        if values.get('manual_nodata') is not None:nd.setText(str(values['manual_nodata']))
        form.addRow('NoData manual',nd)
        auto.setEnabled(not nd.text())
        nd.textChanged.connect(lambda v:auto.setEnabled(not v.strip()))
        self.nd,self.auto=nd,auto
        msg=QLabel('El filtro automático actúa con tres o más bandas activas sin máscara. '
                   'Desactívelo si el negro es válido. El valor manual sustituye al filtro automático. '
                   'En ambos casos deben coincidir todas las bandas seleccionadas antes de aplicar la escala. '
                   'Se respetan NoData y alfa del archivo. Los polígonos se evalúan en el centro de cada píxel.')
        msg.setWordWrap(True)
        body.addWidget(msg)
        ok=QPushButton('Aplicar a los dos módulos')
        ok.clicked.connect(self.accept)
        body.addWidget(ok)
    def accept(self):
        try:
            raw=self.nd.text().strip()
            val=float(raw.replace(',','.')) if raw else None
            if val is not None and not math.isfinite(val):raise ValueError
        except ValueError:
            QMessageBox.warning(self,'NoData','Introduzca un valor finito o deje la casilla vacía.')
            return
        self.values={key:field.text().strip() or None for key,field in self.fields.items()}
        self.values.update(manual_nodata=val,auto_zero=self.auto.isChecked())
        super().accept()

def calculate(parent,o):
    d=QDialog(parent)
    d.setWindowTitle('Tamaño de muestra · Proporción')
    d.resize(435,310)
    layout=QVBoxLayout(d)
    text=QLabel('Para estimar una proporción mediante muestreo aleatorio simple sin reemplazo. '
                'La aproximación normal no garantiza precisión para kriging, para cada estrato ni para sitios con separación mínima.')
    text.setWordWrap(True)
    layout.addWidget(text)
    f=QFormLayout()
    layout.addLayout(f)
    conf=QComboBox()
    conf.addItems(['90','95','99'])
    conf.setCurrentIndex(1)
    f.addRow('Confianza (%)',conf)
    prop,margin=QDoubleSpinBox(),QDoubleSpinBox()
    for box,n in ((prop,50),(margin,5)):
        box.setRange(.01,99.99)
        box.setValue(n)
    pop=QSpinBox()
    pop.setRange(0,2147483647)
    pop.setSpecialValueText('Desconocida o grande')
    f.addRow('Proporción prevista (%)',prop)
    f.addRow('Margen (puntos porcentuales)',margin)
    f.addRow('Población de unidades',pop)
    result=QLabel()
    layout.addWidget(result)
    use=QPushButton('Usar este total')
    layout.addWidget(use)
    def update(*args):
        d.params=dict(confidence=int(conf.currentText())/100,proportion=prop.value()/100,
                      margin=margin.value()/100,population=pop.value())
        d.n=sample_size(**d.params)
        valid=o['n'].minimum()<=d.n<=o['n'].maximum()
        use.setEnabled(valid)
        result.setText(f'{d.n} unidades de muestreo'+('' if valid else ' · fuera del intervalo admitido por el panel'))
    for box in (prop,margin,pop):box.valueChanged.connect(update)
    conf.currentIndexChanged.connect(update)
    use.clicked.connect(d.accept)
    update()
    if d.exec():
        o['n'].setValue(d.n)
        o['sample_size']=dict(d.params,n=d.n)
    d.deleteLater()
