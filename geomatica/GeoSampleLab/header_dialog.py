# SPDX-License-Identifier: GPL-3.0-or-later
"""Edición local del encabezado de uno o ambos informes."""
from pathlib import Path
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QPixmap
from qgis.PyQt.QtWidgets import (QDialog,QFormLayout,QVBoxLayout,QHBoxLayout,QLineEdit,QPlainTextEdit,
    QCheckBox,QLabel,QPushButton,QMessageBox,QFileDialog,QGroupBox)
from .report_header import prepare_logo,header_data

class HeaderDialog(QDialog):
    def __init__(self,parent,module,current):
        super().__init__(parent)
        self.setWindowTitle(f'Encabezado del informe · Módulo {module}')
        self.resize(590,545)
        self.logo=current.get('logo')
        self.values=None
        root=QVBoxLayout(self)
        intro=QLabel('El encabezado aparecerá en todas las páginas. Los campos son opcionales.')
        intro.setWordWrap(True);root.addWidget(intro)
        group=QGroupBox('Logotipos');root.addWidget(group)
        line=QHBoxLayout(group)
        fixed=QLabel();fixed.setPixmap(QPixmap(str(Path(__file__).with_name('icon.png'))).scaled(
            60,60,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        line.addWidget(fixed);line.addWidget(QLabel('GeoSampleLab\nIzquierda'));line.addStretch()
        controls=QVBoxLayout()
        pick=QPushButton('Logo institucional…');pick.clicked.connect(self.select_logo)
        self.clear_button=QPushButton('Quitar logo');self.clear_button.clicked.connect(self.remove_logo)
        controls.addWidget(pick);controls.addWidget(self.clear_button)
        line.addLayout(controls)
        self.image=QLabel();self.image.setAlignment(Qt.AlignmentFlag.AlignCenter);self.image.setFixedSize(120,72)
        self.image.setStyleSheet('border:1px dashed #81959f; border-radius:4px; padding:2px;')
        line.addWidget(self.image)
        self.show_logo()
        form=QFormLayout();form.setVerticalSpacing(8);form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows);root.addLayout(form)
        self.title=QLineEdit(current.get('title',''));self.title.setPlaceholderText('Título del proyecto o estudio')
        self.author=QLineEdit(current.get('author',''));self.author.setPlaceholderText('Nombre del autor o equipo investigador')
        self.description=QPlainTextEdit()
        self.description.setPlainText(current.get('description',''))
        self.description.setPlaceholderText('Objetivo, zona de estudio, campaña o contexto del análisis')
        self.description.setFixedHeight(82)
        form.addRow('Título',self.title);form.addRow('Descripción',self.description);form.addRow('Autor',self.author)
        self.counter=QLabel();self.description.textChanged.connect(self.update_count);self.update_count()
        form.addRow('',self.counter)
        self.both=QCheckBox('Aplicar este encabezado a los dos módulos')
        root.addWidget(self.both)
        self.remember=QCheckBox('Recordar texto y logo en el perfil local de QGIS')
        self.remember.setChecked(True)
        root.addWidget(self.remember)
        info=QLabel('Se conservan los títulos de las secciones científicas. Puede modificar estos datos hasta exportar el informe.')
        info.setWordWrap(True);root.addWidget(info)
        buttons=QHBoxLayout();root.addLayout(buttons)
        reset=QPushButton('Limpiar campos');reset.clicked.connect(self.reset)
        cancel=QPushButton('Cancelar');cancel.clicked.connect(self.reject)
        save=QPushButton('Aplicar');save.setObjectName('primary');save.clicked.connect(self.accept);save.setDefault(True)
        for b in (reset,cancel,pick,self.clear_button):b.setAutoDefault(False)
        buttons.addWidget(reset);buttons.addStretch();buttons.addWidget(cancel);buttons.addWidget(save)
    def update_count(self):
        self.counter.setText(f'Descripción · {len(self.description.toPlainText())} de 300 caracteres')
    def show_logo(self):
        self.clear_button.setEnabled(bool(self.logo))
        if not self.logo:
            self.image.setText('Derecha\nPNG o JPG');return
        image=QPixmap()
        image.loadFromData(self.logo)
        self.image.setPixmap(image.scaled(110,62,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
    def select_logo(self):
        path=QFileDialog.getOpenFileName(self,'Logo institucional','','PNG o JPEG (*.png *.jpg *.jpeg *.PNG *.JPG *.JPEG)')[0]
        if not path:return
        try:self.set_logo(path)
        except Exception as e:QMessageBox.warning(self,'Logotipo',str(e))
    def set_logo(self,path):
        p=Path(path)
        if p.stat().st_size>15*1024*1024:raise ValueError('Seleccione un logotipo PNG o JPEG de hasta 15 MB.')
        data=p.read_bytes()
        if not data:raise ValueError('La imagen seleccionada está vacía.')
        prepare_logo(data)
        self.logo=data;self.show_logo()
    def remove_logo(self):
        self.logo=None;self.show_logo()
    def reset(self):
        self.title.clear();self.description.clear();self.author.clear();self.remove_logo()
    def accept(self):
        data={'title':self.title.text().strip(),'description':self.description.toPlainText().strip(),
              'author':self.author.text().strip(),'logo':self.logo}
        try:
            for key,label,n in [('title','Título',150),('description','Descripción',300),('author','Autor',120)]:
                if len(data[key])>n:raise ValueError(f'El campo «{label}» admite hasta {n} caracteres.')
            # Validar también el espacio tipográfico antes de ejecutar cálculos largos.
            from .report_header import measure_header
            measure_header(header_data({'header':data}))
        except Exception as e:
            QMessageBox.warning(self,'Encabezado',str(e));return
        self.values=data
        super().accept()
