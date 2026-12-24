"""Revisión temática de candidatos. El complemento gestiona la exportación."""
# SPDX-License-Identifier: GPL-3.0-or-later

from collections import Counter
import math

from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QCheckBox, QComboBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QSpinBox, QVBoxLayout, QWidget,
)
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform,
                       QgsPointXY, QgsProject)
from qgis.gui import QgsVertexMarker


def _text(value):
    return '' if value is None else str(value).strip()


def _label(title=''):
    widget = QLabel()
    widget.setTextFormat(Qt.TextFormat.PlainText)
    widget.setWordWrap(True)
    widget.setText(title)
    return widget


def _items(options):
    box = QComboBox()
    for key, label in options:
        box.addItem(label, key)
    box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    box.setMinimumContentsLength(11)
    box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    return box


def _button(title, slot):
    btn = QPushButton(title)
    btn.setAutoDefault(False)
    btn.clicked.connect(slot)
    return btn


class LabelPage(QWidget):
    """Mantiene los diccionarios originales. Guardar no escribe en disco."""
    labelsChanged = pyqtSignal()

    def __init__(self, iface, parent=None):
        super().__init__(parent)
        self.iface = iface
        self.points = []
        self.index = 0
        self._baseline = {}
        self._crs = QgsCoordinateReferenceSystem()
        self._marker = None
        self._loading = False

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        panel = QWidget()
        scroll.setWidget(panel)
        outer.addWidget(scroll)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(7)

        title = _label('Etiquetado de muestras')
        title.setStyleSheet('font-size: 16px; font-weight: bold;')
        layout.addWidget(title)
        self.counts = _label()
        layout.addWidget(self.counts)
        self.progress = QProgressBar()
        self.progress.setFormat('%v de %m verificadas')
        self.progress.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.progress)

        self.editor = QWidget()
        body = QVBoxLayout(self.editor)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(7)
        layout.addWidget(self.editor)
        self.position = _label()
        self.position.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.position.setStyleSheet('font-weight: bold;')
        body.addWidget(self.position)
        nav = QHBoxLayout()
        self.prev = _button('Anterior', lambda: self.go_to(self.index - 1))
        self.jump = QSpinBox()
        self.jump.setToolTip('Escriba el número de orden del punto y pulse Intro.')
        self.jump.setKeyboardTracking(False)
        self.jump.valueChanged.connect(lambda n: self.go_to(n - 1))
        self.next = _button('Siguiente', lambda: self.go_to(self.index + 1))
        nav.addWidget(self.prev)
        nav.addWidget(self.jump, 1)
        nav.addWidget(self.next)
        body.addLayout(nav)
        maps = QHBoxLayout()
        maps.addWidget(_button('Acercar al punto', lambda: self.locate(zoom=True)))
        self.center = QCheckBox('Centrar al avanzar')
        self.center.setChecked(True)
        maps.addWidget(self.center)
        body.addLayout(maps)
        self.map_message = _label()
        self.map_message.hide()
        body.addWidget(self.map_message)

        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self.saved = _items([])
        self.saved.activated.connect(self._use_class)
        self.saved.setToolTip('Reutilice una clase temática ya verificada.')
        form.addRow('Clases usadas', self.saved)
        self.code = QLineEdit()
        self.code.setPlaceholderText('Ej. H01')
        self.name = QLineEdit()
        self.name.setPlaceholderText('Ej. Vegetación herbácea')
        form.addRow('Código', self.code)
        form.addRow('Clase temática', self.name)
        self.source = _items([('', 'Sin indicar'), ('field', 'Observación de campo'),
                              ('photo', 'Fotointerpretación'), ('reference', 'Capa de referencia'),
                              ('other', 'Otra fuente')])
        self.confidence = _items([('', 'Sin indicar'), ('high', 'Alta'),
                                  ('medium', 'Media'), ('low', 'Baja')])
        self.status = _items([('pending', 'Pendiente'), ('verified', 'Verificada'),
                              ('review', 'Dudosa / por revisar'), ('discarded', 'Descartada')])
        self.destination = _items([('pending', 'Sin asignar'), ('training', 'Entrenamiento'),
                                   ('evaluation', 'Evaluación')])
        self.destination.setToolTip('Solo pueden asignarse las muestras verificadas.')
        form.addRow('Fuente', self.source)
        form.addRow('Confianza', self.confidence)
        form.addRow('Estado', self.status)
        form.addRow('Destino', self.destination)
        self.notes = QPlainTextEdit()
        self.notes.setMaximumHeight(70)
        self.notes.setPlaceholderText('Fecha, evidencia disponible o motivo de descarte.')
        self.notes.setTabChangesFocus(True)
        form.addRow('Notas', self.notes)
        body.addLayout(form)
        self.feedback = _label()
        self.feedback.hide()
        body.addWidget(self.feedback)
        actions = QHBoxLayout()
        actions.addWidget(_button('Guardar', self.save_current))
        actions.addWidget(_button('Guardar y avanzar', self._save_next))
        body.addLayout(actions)
        self.pending = _button('Ir a la próxima pendiente', self._next_pending)
        body.addWidget(self.pending)
        body.addWidget(_label('Cada etiqueta guardada se copia en el perfil local. Puede exportar un GeoPackage. '
                              'La asignación manual requiere comprobar la independencia espacial '
                              'del conjunto de evaluación.'))
        layout.addStretch()
        self.status.currentIndexChanged.connect(self._enable_destination)
        for widget in (self.code, self.name, self.notes):
            widget.textChanged.connect(self._changed)
        for widget in (self.source, self.confidence, self.status, self.destination):
            widget.currentIndexChanged.connect(self._changed)
        self._paint_editor()

    def _enable_destination(self, *_):
        verified = self.status.currentData() == 'verified'
        if not verified:
            self.destination.setCurrentIndex(0)
        self.destination.setEnabled(verified)

    def _draft(self):
        return dict(class_id=self.code.text().strip(), class_name=self.name.text().strip(),
                    label_stat=self.status.currentData(), ref_source=self.source.currentData(),
                    confidence=self.confidence.currentData(), sample_set=self.destination.currentData(),
                    notes=self.notes.toPlainText().strip())

    def has_unsaved(self):
        return bool(self.points) and self._baseline != self._draft()

    def _changed(self, *_):
        if self._loading:
            return
        self.feedback.setText('Hay cambios sin guardar.')
        self.feedback.setVisible(self.has_unsaved())

    def confirm_leave(self):
        """Para navegación y sustitución del conjunto de puntos."""
        if not self.has_unsaved():
            return True
        box = QMessageBox(QMessageBox.Icon.Question, 'Etiquetado',
                          '¿Qué desea hacer con los cambios del punto actual?',
                          QMessageBox.StandardButton.NoButton, self)
        save = box.addButton('Guardar', QMessageBox.ButtonRole.AcceptRole)
        discard = box.addButton('Descartar cambios', QMessageBox.ButtonRole.DestructiveRole)
        cancel = box.addButton('Cancelar', QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        if box.clickedButton() == save:
            return self.save_current()
        if box.clickedButton() == discard:
            self._paint_editor()
            return True
        return False

    def load_points(self, points, wkt):
        if not self.confirm_leave():
            return False
        self.clear_marker()
        self.points = points if points is not None else []
        self.index = 0
        self._crs = QgsCoordinateReferenceSystem()
        if wkt:
            if not self._crs.createFromWkt(str(wkt)):
                self._crs = QgsCoordinateReferenceSystem(str(wkt))
        self._paint_editor()
        if self.isVisible() and self.points:
            self.locate()
        return True

    def _refresh_summary(self):
        counts = Counter(p.get('label_stat') or 'pending' for p in self.points)
        self.progress.setVisible(bool(self.points))
        self.progress.setRange(0, max(1, len(self.points)))
        self.progress.setValue(counts['verified'])
        self.counts.setText(
            f"{counts['pending']} pendientes  ·  {counts['review']} dudosas  ·  "
            f"{counts['discarded']} descartadas" if self.points else
            'Genere los puntos de muestreo para comenzar la revisión temática.')
        self.pending.setEnabled(any(j != self.index and (p.get('label_stat') or 'pending') == 'pending'
                                    for j, p in enumerate(self.points)))
        classes = sorted({(_text(p.get('class_id')), _text(p.get('class_name')))
                          for p in self.points if p.get('label_stat') == 'verified'})
        self.saved.clear()
        self.saved.addItem('Elegir clase existente' if classes else 'Sin clases guardadas', None)
        for code, name in classes:
            self.saved.addItem(f'{code}  ·  {name}', (code, name))
        self.saved.setEnabled(bool(classes))

    def _use_class(self, index):
        pair = self.saved.itemData(index)
        if pair:
            self.code.setText(pair[0])
            self.name.setText(pair[1])
        self.saved.setCurrentIndex(0)

    def _paint_editor(self):
        self._loading = True
        try:
            self._refresh_summary()
            self.editor.setVisible(bool(self.points))
            self.map_message.hide()
            self.feedback.hide()
            if not self.points:
                self._baseline = {}
                return
            p = self.points[self.index]
            self.jump.blockSignals(True)
            self.jump.setRange(1, len(self.points))
            self.jump.setValue(self.index + 1)
            self.jump.blockSignals(False)
            self.prev.setEnabled(self.index > 0)
            self.next.setEnabled(self.index + 1 < len(self.points))
            self.position.setText(
                f"{p.get('point_id', self.index+1)}  ·  Estrato {p.get('cluster_id', '—')}"
                f"\nX  {float(p['x_coord']):.3f}     Y  {float(p['y_coord']):.3f}")
            self.code.setText(_text(p.get('class_id')))
            self.name.setText(_text(p.get('class_name')))
            self.notes.setPlainText(_text(p.get('notes')))
            for key, box in [('ref_source', self.source), ('confidence', self.confidence),
                             ('label_stat', self.status), ('sample_set', self.destination)]:
                box.setCurrentIndex(max(0, box.findData(p.get(key, ''))))
            self._enable_destination()
            self._baseline = self._draft()
        finally:
            self._loading = False

    def go_to(self, index):
        if not self.points or index == self.index:
            return
        if not 0 <= index < len(self.points) or not self.confirm_leave():
            self.jump.blockSignals(True)
            self.jump.setValue(self.index + 1)
            self.jump.blockSignals(False)
            return
        self.index = index
        self._paint_editor()
        self.locate()

    def _next_pending(self):
        for offset in range(1, len(self.points)):
            index = (self.index + offset) % len(self.points)
            if (self.points[index].get('label_stat') or 'pending') == 'pending':
                self.go_to(index)
                return

    def _error(self, text, field):
        self.feedback.setText(text)
        self.feedback.show()
        field.setFocus()
        return False

    def save_current(self):
        """Valida la etiqueta sin tocar las coordenadas ni el estrato espectral."""
        if not self.points:
            return False
        item = self._draft()
        if item['label_stat'] == 'verified':
            for key, field, message in [
                    ('class_id', self.code, 'Indique el código de la clase.'),
                    ('class_name', self.name, 'Indique el nombre de la cobertura.'),
                    ('ref_source', self.source, 'Seleccione la fuente de verificación.')]:
                if not item[key]:
                    return self._error(message, field)
            for j, p in enumerate(self.points):
                if j == self.index or p.get('label_stat') != 'verified':
                    continue
                same_code = _text(p.get('class_id')).casefold() == item['class_id'].casefold()
                same_name = _text(p.get('class_name')).casefold() == item['class_name'].casefold()
                if same_code != same_name:
                    return self._error('El código y la cobertura difieren de una etiqueta verificada. '
                                       'Revise las clases guardadas.', self.code)
                if same_name:
                    item['class_id'] = _text(p['class_id'])
                    item['class_name'] = _text(p['class_name'])
        else:
            item['sample_set'] = 'pending'
        changed = any(self.points[self.index].get(k) != v for k, v in item.items())
        self.points[self.index].update(item)
        self._paint_editor()
        self.feedback.setText('Etiqueta guardada en la sesión. Exporte los puntos para conservarla.')
        self.feedback.show()
        if changed:
            self.labelsChanged.emit()
        return True

    def _save_next(self):
        if self.save_current() and self.index + 1 < len(self.points):
            self.go_to(self.index + 1)

    def clear_marker(self):
        marker, self._marker = self._marker, None
        if marker is not None:
            try:
                scene = marker.scene()
                if scene is not None:
                    scene.removeItem(marker)
            except RuntimeError:
                # QGIS puede haber destruido ya el lienzo al cerrar el proyecto.
                pass

    def locate(self, zoom=False):
        """Transforma al SRC del lienzo y muestra el punto con un anillo visible."""
        self.clear_marker()
        self.map_message.hide()
        if not self.points or self.iface is None:
            return
        try:
            canvas = self.iface.mapCanvas()
            target = canvas.mapSettings().destinationCrs()
            if not (target.isValid() and self._crs.isValid()):
                raise ValueError('Revise los sistemas de referencia del ráster y del mapa.')
            row = self.points[self.index]
            source = QgsPointXY(float(row['x_coord']), float(row['y_coord']))
            pt = QgsCoordinateTransform(self._crs, target, QgsProject.instance()).transform(source)
            if not all(math.isfinite(v) for v in (pt.x(), pt.y())):
                raise ValueError('Coordenadas fuera del dominio de transformación.')
            if zoom or self.center.isChecked():
                canvas.setCenter(pt)
                if zoom:
                    # No alejar una vista que ya muestra más detalle.
                    canvas.zoomScale(min(500.0, canvas.scale()) if canvas.scale() > 0 else 500.0)
            self._marker = QgsVertexMarker(canvas)
            self._marker.setIconType(QgsVertexMarker.IconType.ICON_CIRCLE)
            self._marker.setIconSize(19)
            self._marker.setPenWidth(3)
            self._marker.setColor(QColor('#D63D2D'))
            self._marker.setFillColor(QColor(255, 255, 255, 45))
            self._marker.setCenter(pt)
            canvas.refresh()
        except Exception as exc:
            self.clear_marker()
            self.map_message.setText('No se pudo ubicar el punto en el mapa. ' + str(exc))
            self.map_message.show()

    def showEvent(self, event):
        super().showEvent(event)
        if self.points:
            self.locate()

    def hideEvent(self, event):
        self.clear_marker()
        super().hideEvent(event)

    def closeEvent(self, event):
        if not self.confirm_leave():
            event.ignore()
            return
        self.clear_marker()
        super().closeEvent(event)
