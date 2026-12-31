"""Anki Desktop photo editor for species galleries."""
from __future__ import annotations

from weakref import ref
from functools import partial

from aqt import gui_hooks, mw
from aqt.operations import CollectionOp
from aqt.browser.previewer import Previewer
from aqt.qt import (QAction, QCheckBox, QComboBox, QDialog, QHBoxLayout, QLabel,
                    QListWidgetItem, QPixmap, QIcon, QPushButton, QKeySequence,
                    QSize, QShortcut, Qt, QVBoxLayout, QAbstractScrollArea,
                    QMenu, QTimer, QUrl, QPainter, QPalette,
                    QColor, QPen, QRect, QEvent, QToolTip, QSizePolicy, pyqtSignal)
from aqt.utils import showWarning, tooltip, askUser, openLink

from . import core, engine, filters, recovery
from .recovery_dialog import RecoveryDialog
from .settings import SettingsDialog
from .rejections import (STATE_PATH, entry_sources, entry_ids, photo_id,
                         rejected_ids, record_rejections, update_rejections, clear_rejections)

ROLE = Qt.ItemDataRole.UserRole
ROWS = 2
COLUMNS = 5
GRID_SIZE = QSize(174, 166)
ICON_SIZE = QSize(240, 180)
CELL_GAP = 3
quick_replacements = set()
last_previewer = None


class PhotoGrid(QAbstractScrollArea):
    """Five-column painted grid, independent of Anki's item-view stylesheet."""

    currentRowChanged = pyqtSignal(int)
    currentItemChanged = pyqtSignal(object, object)
    itemDoubleClicked = pyqtSignal(object)
    capacityChanged = pyqtSignal(int)

    def __init__(self, on_scroll=None, expandable=False):
        super().__init__()
        self.on_scroll = on_scroll
        self.expandable = expandable
        self.loading = True
        self._items = []
        self._current = -1
        self._capacity = 0
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumWidth(COLUMNS * 105 + 2 * self.frameWidth())
        if expandable:
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            self.setMinimumHeight(GRID_SIZE.height() + 2 * self.frameWidth())
        else:
            self.setFixedHeight(ROWS * GRID_SIZE.height() + 2 * self.frameWidth())
        bar = self.verticalScrollBar()
        bar.setEnabled(True)
        if self.on_scroll:
            bar.actionTriggered.connect(self.scroll_attempt)
            bar.sliderReleased.connect(self.scroll_attempt)

    def visible_rows(self):
        if not self.expandable:
            return ROWS
        return max(1, round(self.viewport().height() / GRID_SIZE.height()))

    def row_height(self):
        return max(1, self.viewport().height() // self.visible_rows())

    def visible_capacity(self):
        return COLUMNS * self.visible_rows()

    def count(self):
        return len(self._items)

    def item(self, row):
        return self._items[row] if 0 <= row < len(self._items) else None

    def currentRow(self):
        return self._current

    def currentItem(self):
        return self.item(self._current)

    def addItem(self, item):
        self._items.append(item)
        self.update_scroll_range()
        self.viewport().update()

    def takeItem(self, row):
        if not 0 <= row < self.count():
            return None
        old = self.currentItem()
        old_row = self._current
        item = self._items.pop(row)
        if row < self._current:
            self._current -= 1
        elif row == self._current:
            self._current = min(row, self.count() - 1)
        self.update_scroll_range()
        self._notify_selection(old, old_row)
        self.viewport().update()
        return item

    def clear(self):
        old = self.currentItem()
        old_row = self._current
        self._items.clear()
        self._current = -1
        self.update_scroll_range()
        self._notify_selection(old, old_row)
        self.viewport().update()

    def _notify_selection(self, old, old_row):
        if old_row != self._current:
            self.currentRowChanged.emit(self._current)
        if old is not self.currentItem():
            self.currentItemChanged.emit(self.currentItem(), old)

    def setCurrentRow(self, row):
        row = row if 0 <= row < self.count() else -1
        if row == self._current:
            return
        old = self.currentItem()
        old_row = self._current
        self._current = row
        if row >= 0:
            self.ensure_row_visible(row)
        self._notify_selection(old, old_row)
        self.viewport().update()

    def ensure_row_visible(self, row):
        bar = self.verticalScrollBar()
        top = (row // COLUMNS) * self.row_height()
        bottom = top + self.row_height()
        if top < bar.value():
            bar.setValue(top)
        elif bottom > bar.value() + self.viewport().height():
            bar.setValue(bottom - self.viewport().height())

    def update_scroll_range(self):
        bar = self.verticalScrollBar()
        rows = (self.count() + COLUMNS - 1) // COLUMNS
        height = self.row_height()
        bar.setPageStep(self.viewport().height())
        bar.setSingleStep(max(12, height // 3))
        bar.setRange(0, max(0, rows * height - self.viewport().height()))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_scroll_range()
        capacity = self.visible_capacity()
        if capacity != self._capacity:
            self._capacity = capacity
            self.capacityChanged.emit(capacity)
        self.viewport().update()

    def scrollContentsBy(self, dx, dy):
        self.viewport().update()

    def cell_rect(self, index):
        row, column = divmod(index, COLUMNS)
        width = self.viewport().width()
        height = self.row_height()
        left = column * width // COLUMNS
        right = (column + 1) * width // COLUMNS
        top = row * height - self.verticalScrollBar().value()
        return QRect(left, top, right - left, height)

    def visualItemRect(self, item):
        try:
            return self.cell_rect(self._items.index(item))
        except ValueError:
            return QRect()

    def index_at(self, point):
        if not self.viewport().rect().contains(point):
            return -1
        width = max(1, self.viewport().width())
        column = min(COLUMNS - 1, ((point.x() + 1) * COLUMNS - 1) // width)
        row = (point.y() + self.verticalScrollBar().value()) // self.row_height()
        index = row * COLUMNS + column
        return index if index < self.count() else -1

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setFont(self.font())
        palette = self.palette()
        painter.fillRect(self.viewport().rect(), palette.color(QPalette.ColorRole.Base))
        first = self.verticalScrollBar().value() // self.row_height() * COLUMNS
        last = min(self.count(), first + (self.visible_rows() + 2) * COLUMNS)
        for index in range(first, last):
            cell = self.cell_rect(index)
            if not cell.intersects(self.viewport().rect()):
                continue
            self.paint_photo(painter, self._items[index], cell, index == self._current, palette)
        painter.end()

    def paint_photo(self, painter, item, cell, selected, palette):
        tile = cell.adjusted(2, 2, -2, -2)
        if selected:
            highlight = palette.color(QPalette.ColorRole.Highlight)
            tint = QColor(highlight)
            tint.setAlpha(38)
            painter.fillRect(tile, tint)
            painter.setPen(QPen(highlight, 2))
            painter.drawRect(tile.adjusted(1, 1, -1, -1))
        inner = tile.adjusted(CELL_GAP, CELL_GAP, -CELL_GAP, -CELL_GAP)
        metrics = painter.fontMetrics()
        line_height = metrics.height() + 1
        lines = item.text().splitlines()[:2]
        label_height = max(1, len(lines)) * line_height
        photo_rect = QRect(inner.x(), inner.y(), inner.width(),
                           max(1, inner.height() - label_height - 3))
        icon = item.icon()
        image = icon.pixmap(ICON_SIZE) if not icon.isNull() else QPixmap()
        if not image.isNull():
            size = image.size().scaled(photo_rect.size(), Qt.AspectRatioMode.KeepAspectRatio)
            target = QRect(photo_rect.x() + (photo_rect.width() - size.width()) // 2,
                           photo_rect.y() + (photo_rect.height() - size.height()) // 2,
                           size.width(), size.height())
            painter.drawPixmap(target, image)
        else:
            painter.setPen(palette.color(QPalette.ColorRole.Text))
            painter.drawText(photo_rect, int(Qt.AlignmentFlag.AlignCenter),
                             'Loading…' if self.loading else 'Preview unavailable')
        painter.setPen(palette.color(QPalette.ColorRole.Text))
        label_top = inner.bottom() - label_height + 1
        for line_index, line in enumerate(lines):
            text = metrics.elidedText(line, Qt.TextElideMode.ElideRight, inner.width())
            text_rect = QRect(inner.x(), label_top + line_index * line_height,
                              inner.width(), line_height)
            painter.drawText(text_rect, int(Qt.AlignmentFlag.AlignCenter), text)

    @staticmethod
    def mouse_position(event):
        return event.position().toPoint() if hasattr(event, 'position') else event.pos()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            row = self.index_at(self.mouse_position(event))
            if row >= 0:
                self.setFocus(Qt.FocusReason.MouseFocusReason)
                self.setCurrentRow(row)
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            row = self.index_at(self.mouse_position(event))
            if row >= 0:
                self.setCurrentRow(row)
                self.itemDoubleClicked.emit(self.item(row))
                event.accept()
                return
        super().mouseDoubleClickEvent(event)

    def viewportEvent(self, event):
        if event.type() == QEvent.Type.ToolTip:
            row = self.index_at(event.pos())
            item = self.item(row)
            if item is not None and item.toolTip():
                QToolTip.showText(event.globalPos(), item.toolTip(), self.viewport())
            else:
                QToolTip.hideText()
            return True
        return super().viewportEvent(event)

    def scroll_attempt(self, *_):
        if not self.loading and self.on_scroll:
            self.on_scroll()

    def set_loading(self, loading):
        self.loading = loading
        self.viewport().update()

    def wheelEvent(self, event):
        super().wheelEvent(event)
        if event.angleDelta().y() < 0 or event.pixelDelta().y() < 0:
            self.scroll_attempt()
        event.accept()

    def keyPressEvent(self, event):
        key = event.key()
        offsets = {
            Qt.Key.Key_Left: -1, Qt.Key.Key_Right: 1, Qt.Key.Key_Up: -COLUMNS,
            Qt.Key.Key_Down: COLUMNS, Qt.Key.Key_PageUp: -self.visible_capacity(),
            Qt.Key.Key_PageDown: self.visible_capacity(),
        }
        if key in offsets or key in (Qt.Key.Key_Home, Qt.Key.Key_End, Qt.Key.Key_Space):
            if self.count():
                if key == Qt.Key.Key_Home:
                    row = 0
                elif key == Qt.Key.Key_End:
                    row = self.count() - 1
                else:
                    offset = offsets.get(key, self.visible_capacity())
                    row = max(0, min(self.count() - 1, max(0, self._current) + offset))
                self.setCurrentRow(row)
                if key in (Qt.Key.Key_Down, Qt.Key.Key_PageDown, Qt.Key.Key_End, Qt.Key.Key_Space):
                    self.scroll_attempt()
            event.accept()
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and self.currentItem() is not None:
            self.itemDoubleClicked.emit(self.currentItem())
            event.accept()
            return
        super().keyPressEvent(event)


def current_note(previewer=None):
    if not mw.col:
        return None
    if previewer is not None:
        if not getattr(previewer, '_open', False):
            return None
        card = previewer.card()
    else:
        card = mw.reviewer.card if mw.state == 'review' else None
    if card is None:
        return None
    note = mw.col.get_note(card.nid)
    if 'Images' not in note or 'iNaturalist ID' not in note:
        return None
    taxon = engine.plain(note['iNaturalist ID'])
    if not taxon.isdigit() or int(taxon) <= 0:
        return None
    return note


def previewer_for_webview(webview):
    context = getattr(webview, '_bridge_context', None)
    if isinstance(context, Previewer) and getattr(context, '_web', None) is webview:
        return context
    # The preview webview is also a child of its preview dialog.
    parent = webview.parentWidget()
    while parent is not None:
        if isinstance(parent, Previewer) and getattr(parent, '_web', None) is webview:
            return parent
        parent = parent.parentWidget()
    return None


def pixmap(data, w, h):
    p = QPixmap()
    if data and p.loadFromData(data):
        return p.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation)
    return QPixmap()


class PhotoDialog(QDialog):
    def __init__(self, note, selected, parent=None):
        super().__init__(parent if parent is not None else mw)
        self.setWindowTitle('Species Photo Editor')
        screen = self.screen().availableGeometry()
        self.resize(min(1060, screen.width() - 32), min(1192, screen.height() - 64))
        self.note_id = note.id
        self.collection = mw.col
        self.taxon = engine.plain(note['iNaturalist ID'])
        self.scientific = engine.plain(note['Scientific']) if 'Scientific' in note else self.taxon
        self.original = note['Images']
        self.entries = core.split_gallery(self.original)
        self.pending = set()
        self.unblocked = set()
        self.history = []
        self.photos = {}
        self.icons = {}
        self.next_page = 1
        self.exhausted = False
        self.busy = False
        self.closed = False
        self.saving = False
        self.limit = 0
        self.started = False
        self.initial_ready = False
        self.initial_target = 0
        self.pages_in_batch = 0
        self.api_error = ''
        self.gallery_areas = {}
        self.photo_metadata = {}
        self.gallery_icons = {}
        self.gallery_loading = set()
        self.alternatives_loading = set()
        self.auto_paused = False
        self.media_dir = self.collection.media.dir()
        self.auto_timer = QTimer(self)
        self.auto_timer.setSingleShot(True)
        self.auto_timer.timeout.connect(self.maybe_load_more)
        self.resize_timer = QTimer(self)
        self.resize_timer.setSingleShot(True)
        self.resize_timer.timeout.connect(self.fill_viewport)
        self.resize_timer.timeout.connect(self.update_buttons)
        config = mw.addonManager.getConfig(__name__) or {}
        self.cache_path = config.get('batch_cache_path', '')
        self.replacement_sizes = core.enabled_sizes(config.get('replacement_sizes'))

        root = QVBoxLayout(self)
        heading = QLabel(self.scientific + '  •  iNaturalist ' + self.taxon)
        heading.setTextFormat(Qt.TextFormat.PlainText)
        root.addWidget(heading)
        root.addWidget(QLabel('Current gallery — select a photo to edit, or double-click to open'))
        self.gallery = PhotoGrid()
        root.addWidget(self.gallery)
        self.empty_gallery = QLabel('Empty gallery')
        root.addWidget(self.empty_gallery)

        moves = QHBoxLayout()
        root.addLayout(moves)
        self.up = self.button(moves, 'Move earlier', lambda: self.move(-1))
        self.down = self.button(moves, 'Move later', lambda: self.move(1))
        self.delete = self.button(moves, 'Delete selected photo', self.delete_selected)
        moves.addStretch(1)
        self.recover = self.button(moves, 'Recover blacklisted images…', self.recover_blacklisted)
        root.addSpacing(8)

        self.blocked = filters.settings(config)
        self.generation = 0
        self.sex_cache = {}
        self.active_sex = 'Both'
        selector = QHBoxLayout()
        self.alternatives_heading = QLabel()
        selector.addWidget(self.alternatives_heading)
        selector.addStretch(1)
        selector.addWidget(QLabel('Sex'))
        self.sex = QComboBox()
        self.sex.addItems(['Both','Male','Female'])
        self.sex.setToolTip('Both includes records with no sex annotation.')
        selector.addWidget(self.sex)
        root.addLayout(selector)
        self.candidates = PhotoGrid(self.queue_auto_load, expandable=True)
        root.addWidget(self.candidates, 1)
        self.candidates.capacityChanged.connect(lambda *_: self.resize_timer.start(150))

        controls = QHBoxLayout()
        root.addLayout(controls)
        self.replace = self.button(controls, 'Replace selected photo', self.replace_selected)
        self.add = self.button(controls, 'Add selected candidate', self.add_selected)
        self.undo = self.button(controls, 'Undo last edit', self.undo_edit)
        controls.addStretch(1)
        self.more = self.button(controls, 'Load more', self.load_more)
        self.full = self.button(controls, 'Open full-resolution photo', self.open_photo)
        self.status = QLabel('Preparing candidates…')
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        root.addWidget(self.status)
        footer = QHBoxLayout()
        root.addLayout(footer)
        self.reject_check = QPushButton('Blacklist removed photos: ON')
        self.reject_check.setCheckable(True)
        self.reject_check.setChecked(True)
        self.reject_check.toggled.connect(lambda checked: self.reject_check.setText('Blacklist removed photos: ' + ('ON' if checked else 'OFF')))
        footer.addWidget(self.reject_check)
        footer.addStretch(1)
        self.save = self.button(footer, 'Save changes', self.save_edits)
        self.cancel = self.button(footer, 'Cancel', self.reject)
        self.gallery.currentRowChanged.connect(self.show_current)
        self.gallery.itemDoubleClicked.connect(self.open_current_photo)
        self.candidates.currentItemChanged.connect(lambda *_: self.update_buttons())
        self.candidates.itemDoubleClicked.connect(lambda *_: self.open_photo())
        self.sex.currentIndexChanged.connect(self.switch_sex)
        self.finished.connect(self.on_finished)
        self.refresh_gallery(selected)
        self.update_buttons()

    def switch_sex(self, *_):
        if self.saving or self.closed:
            return
        self.auto_timer.stop()
        self.resize_timer.stop()
        self.generation += 1
        self.alternatives_loading.clear()
        self.sex_cache[self.active_sex] = (self.photos, self.next_page, self.exhausted, self.limit)
        self.active_sex = self.sex.currentText()
        self.photos, self.next_page, self.exhausted, self.limit = self.sex_cache.get(
            self.active_sex, ({}, 1, False, 0))
        self.candidates.blockSignals(True)
        self.candidates.clear()
        self.candidates.blockSignals(False)
        self.busy = self.auto_paused = self.initial_ready = False
        self.api_error = ''
        self.limit = max(self.limit, 10)
        if self.started:
            self.load_more(initial=True)

    def showEvent(self, event):
        super().showEvent(event)
        if not self.started:
            QTimer.singleShot(0, self.start_initial_load)

    def start_initial_load(self):
        if self.started or self.closed:
            return
        self.started = True
        self.initial_target = 10
        self.limit = self.initial_target
        self.load_more(initial=True)

    def button(self, layout, text, callback):
        button = QPushButton(text)
        button.clicked.connect(lambda _checked=False: callback())
        layout.addWidget(button)
        return button

    def reject(self):
        if not self.saving:
            super().reject()

    def closeEvent(self, event):
        if self.saving:
            event.ignore()
        else:
            super().closeEvent(event)

    def on_finished(self, _result):
        self.closed = True
        self.auto_timer.stop()
        self.resize_timer.stop()

    def refresh_gallery(self, selected=0):
        self.gallery.blockSignals(True)
        self.gallery.clear()
        for i, entry in enumerate(self.entries):
            url = entry_sources(entry)[0]
            item = QListWidgetItem(self.gallery_item_text(i, entry))
            item.setData(ROLE, url)
            item.setToolTip(engine.plain(core.entry_credit(entry)) or url)
            if url in self.gallery_icons:
                icon = self.gallery_icons[url]
                item.setIcon(icon)
                if icon.isNull():
                    item.setToolTip(item.toolTip() + '\nPreview unavailable; double-click to open.')
            self.gallery.addItem(item)
        if self.entries:
            self.gallery.setCurrentRow(max(0, min(selected, len(self.entries) - 1)))
        self.gallery.setVisible(bool(self.entries))
        self.empty_gallery.setVisible(not self.entries)
        self.gallery.blockSignals(False)
        self.show_current()
        self.fetch_gallery_icons()

    def gallery_item_text(self, index, entry):
        url = entry_sources(entry)[0]
        identity = photo_id(url)
        variant = core.entry_size(entry) if identity else None
        area = self.gallery_areas.get(url) or core.variant_area(self.photo_metadata.get(identity, {}), variant)
        label = variant.capitalize() if variant else 'Card photo'
        credit = engine.plain(core.entry_credit(entry)) or 'Unknown photographer'
        return f'#{index + 1} · {credit}\n{label} · {core.resolution_label(area)}'

    def selected_variant(self):
        row = self.gallery.currentRow()
        return core.replacement_size(self.entries, row if row >= 0 else None, self.replacement_sizes)

    def candidate_item_text(self, photo):
        variant = self.selected_variant()
        entry = engine.image_entry(photo, variant) or ''
        credit = engine.plain(core.entry_credit(entry)) or core.contributor_label(photo)
        size = core.resolution_label(core.variant_area(photo, variant))
        return f'{credit}\n{variant.capitalize()} · {size}'

    def refresh_gallery_labels(self):
        for index, entry in enumerate(self.entries):
            item = self.gallery.item(index)
            if item is not None:
                item.setText(self.gallery_item_text(index, entry))
        self.gallery.viewport().update()

    def show_current(self, *_):
        for row in range(self.candidates.count()):
            item = self.candidates.item(row)
            photo = self.photos.get(item.data(ROLE))
            if photo:
                item.setText(self.candidate_item_text(photo))
        self.candidates.viewport().update()
        self.update_buttons()

    def fetch_gallery_icons(self):
        urls = dict.fromkeys(entry_sources(entry)[0] for entry in self.entries)
        missing = [url for url in urls if url not in self.gallery_icons and url not in self.gallery_loading]
        self.gallery_loading.update(missing)
        self.update_buttons()
        for url in missing:
            mw.taskman.run_in_background(
                partial(core.gallery_thumbnail, url, self.media_dir),
                partial(self.gallery_thumbnail_ready, url), uses_collection=False)

    def gallery_thumbnail_ready(self, url, future):
        if self.closed:
            return
        self.gallery_loading.discard(url)
        try:
            result = future.result()
        except Exception:
            result = core.GalleryThumbnail(b'')
        icon = QIcon(pixmap(result.data, ICON_SIZE.width(), ICON_SIZE.height()))
        self.gallery_icons[url] = icon
        if result.area:
            self.gallery_areas[url] = result.area
        for i in range(self.gallery.count()):
            item = self.gallery.item(i)
            if item.data(ROLE) == url:
                self.show_thumbnail(item, icon)
                item.setText(self.gallery_item_text(i, self.entries[i]))
        self.gallery.viewport().update()
        self.update_buttons()
        if not self.gallery_loading:
            self.fill_viewport()

    @staticmethod
    def show_thumbnail(item, icon):
        item.setIcon(icon)
        if icon.isNull():
            item.setToolTip(item.toolTip() + '\nPreview unavailable; double-click to open.')

    def open_current_photo(self, item):
        url = item.data(ROLE)
        local = core.gallery_media_path(url, self.media_dir)
        if local is not None:
            openLink(QUrl.fromLocalFile(str(local)).toString())
        elif QUrl(url).scheme().lower() in ('https', 'http'):
            openLink(core.gallery_url(url, 'original'))
        else:
            showWarning('This photo does not have a browser-accessible URL.', parent=self)

    def ordered(self):
        return core.rank_candidates(self.photos, self.entries, self.taxon, self.pending, self.unblocked)

    def selected_photo(self):
        item = self.candidates.currentItem()
        return self.photos.get(item.data(ROLE)) if item else None

    def update_buttons(self):
        i = self.gallery.currentRow()
        selected = self.selected_photo() is not None
        self.replace.setEnabled(i >= 0 and selected and not self.busy)
        self.add.setEnabled(selected and not self.busy)
        self.delete.setEnabled(i >= 0 and not self.busy)
        self.recover.setEnabled(not self.busy and not self.saving)
        self.up.setEnabled(i > 0 and not self.busy)
        self.down.setEnabled(0 <= i < len(self.entries) - 1 and not self.busy)
        self.undo.setEnabled(bool(self.history) and not self.busy)
        loading = self.busy or bool(self.gallery_loading) or not self.initial_ready
        self.sex.setEnabled(not self.saving)
        self.candidates.set_loading(self.busy)
        self.gallery.set_loading(bool(self.gallery_loading))
        if loading:
            self.auto_timer.stop()
        more_available = not self.exhausted or self.candidates.count() < len(self.ordered())
        ready_for_more = not loading and more_available
        self.more.setText('Retry loading' if self.auto_paused else 'Load more')
        self.more.setVisible(ready_for_more)
        self.more.setEnabled(ready_for_more)
        label = 'iNaturalist · Research-grade alternatives'
        self.alternatives_heading.setText(label + (' · Scroll for more' if not self.auto_paused and (more_available or self.candidates.verticalScrollBar().maximum() > 0) else ''))
        self.full.setEnabled(selected)
        self.save.setEnabled(self.has_changes() and not self.busy)

    def render(self):
        ordered = self.ordered()
        eligible = {p['id']: p for p in ordered}
        selected = self.selected_photo()
        previous = selected['id'] if selected else None
        self.candidates.blockSignals(True)

        # Preserve displayed order and scroll position; new pages append.
        displayed = set()
        for row in range(self.candidates.count() - 1, -1, -1):
            item = self.candidates.item(row)
            identity = item.data(ROLE)
            if identity not in eligible:
                self.candidates.takeItem(row)
            else:
                displayed.add(identity)
                if identity in self.icons:
                    icon = self.icons[identity]
                    item.setIcon(icon)
                    if icon.isNull():
                        item.setToolTip(core.contributor_label(eligible[identity]) + '\nPreview unavailable; double-click to open.')
        for photo in ordered:
            if self.candidates.count() >= self.limit:
                break
            if photo['id'] in displayed:
                continue
            item = QListWidgetItem(self.candidate_item_text(photo))
            item.setData(ROLE, photo['id'])
            item.setToolTip(core.contributor_label(photo) + '\nPhoto ' + photo['id'])
            if photo['id'] in self.icons:
                icon = self.icons[photo['id']]
                item.setIcon(icon)
                if icon.isNull():
                    item.setToolTip(item.toolTip() + '\nPreview unavailable; double-click to open.')
            self.candidates.addItem(item)
        for row in range(self.candidates.count()):
            if self.candidates.item(row).data(ROLE) == previous:
                self.candidates.setCurrentRow(row)
                break
        if self.candidates.currentRow() < 0 and self.candidates.count():
            self.candidates.setCurrentRow(0)
        self.candidates.blockSignals(False)
        self.candidates.viewport().update()
        if self.auto_paused and self.api_error:
            self.status.setText(f'iNaturalist: {self.api_error}')
        else:
            self.status.setText(
                f'{len(ordered)} eligible alternatives loaded · showing {self.candidates.count()} · '
                f'{len(self.entries)} gallery photos · {len(self.pending)} pending rejections · {len(self.unblocked)} pending recoveries' +
                (' · No further API pages' if self.exhausted else '')
            )
        self.refresh_gallery_labels()
        self.update_buttons()

    def fetch_icons(self):
        self.busy = True
        self.render()
        missing = [(row, identity) for row in range(self.candidates.count())
                   if (identity := self.candidates.item(row).data(ROLE)) not in self.icons]
        if not missing:
            self.finish_batch()
            return
        self.alternatives_loading = {identity for _, identity in missing}
        self.status.setText('Loading iNaturalist thumbnails…')
        self.update_buttons()
        for row, identity in missing:
            mw.taskman.run_in_background(
                partial(core.candidate_thumbnail, self.photos[identity]),
                partial(self.candidate_thumbnail_ready, self.generation, row, identity),
                uses_collection=False)

    def candidate_thumbnail_ready(self, token, row, identity, future):
        if self.closed or token != self.generation:
            return
        self.alternatives_loading.discard(identity)
        try:
            data = future.result()
        except Exception:
            data = b''
        icon = QIcon(pixmap(data, ICON_SIZE.width(), ICON_SIZE.height()))
        self.icons[identity] = icon
        item = self.candidates.item(row)
        if item is not None and item.data(ROLE) == identity:
            self.show_thumbnail(item, icon)
            self.candidates.viewport().update()
        if not self.alternatives_loading:
            self.finish_batch()

    def finish_batch(self):
        self.busy = False
        self.initial_ready = True
        self.render()
        self.fill_viewport()

    def fill_viewport(self):
        if not self.can_paginate() or not self.isVisible():
            return
        capacity = self.candidates.visible_capacity()
        if self.candidates.count() < capacity and (
            not self.exhausted or self.candidates.count() < len(self.ordered())
        ):
            self.load_more(target=min(capacity, self.candidates.count()+10))

    def can_paginate(self):
        return self.initial_ready and not (
            self.closed or self.busy or self.gallery_loading or self.auto_paused
        )

    def queue_auto_load(self, *_):
        if self.can_paginate():
            self.auto_timer.start(100)

    def maybe_load_more(self):
        if not self.can_paginate() or not self.isVisible() or not self.more.isEnabled():
            return
        bar = self.candidates.verticalScrollBar()
        if bar.maximum() - bar.value() <= self.candidates.row_height():
            self.load_more()

    def load_more(self, initial=False, target=None):
        if self.busy or self.closed or (self.gallery_loading and not initial):
            return
        retry = self.auto_paused
        self.auto_paused = False
        self.api_error = ''
        if target is not None:
            self.limit = max(target, self.candidates.count())
        elif not initial and not retry:
            self.limit = self.candidates.count() + 10
        elif retry and self.limit <= self.candidates.count():
            self.limit = self.candidates.count() + 10
        self.pages_in_batch = 0
        self.busy = True
        self.update_buttons()
        self.retrieve_until_target()

    def retrieve_until_target(self):
        if self.closed:
            return
        if len(self.ordered()) >= self.limit or self.exhausted:
            self.fetch_icons()
            return
        if self.pages_in_batch >= core.QUICK_SEARCH_PAGES:
            self.auto_paused = True
            self.api_error = 'Search batch limit reached. Retry loading to continue.'
            self.fetch_icons()
            return
        page = self.next_page
        taxon, cache_path = self.taxon, self.cache_path
        sex = self.active_sex
        blocked = self.blocked
        self.status.setText(f'Retrieving iNaturalist observations (page {page})…')
        self.update_buttons()

        token = self.generation
        def done(future):
            if self.closed or token != self.generation:
                return
            try:
                photos, self.next_page, self.exhausted = future.result()
            except Exception as error:
                self.auto_paused = True
                self.api_error = str(error)
                self.fetch_icons()
                return
            self.photos.update(photos)
            self.photo_metadata.update(photos)
            self.pages_in_batch += 1
            self.refresh_gallery_labels()
            self.retrieve_until_target()

        def fetch():
            return core.fetch_candidates(taxon, page, 1, cache_path, blocked, sex)
        mw.taskman.run_in_background(fetch, done, uses_collection=False)

    def remember(self):
        self.history.append((list(self.entries), set(self.pending), set(self.unblocked), self.gallery.currentRow()))

    def mark_removed(self, entry):
        if self.reject_check.isChecked():
            identities = entry_ids(entry)
            self.pending.update(identities)
            self.unblocked.difference_update(identities)

    def change(self, photo, index):
        if not photo or self.busy:
            return
        try:
            if photo['id'] in (rejected_ids(self.taxon) - self.unblocked) | self.pending:
                raise ValueError('Photograph is blacklisted.')
            new = core.make_replacement(self.entries, index, photo, self.selected_variant())
        except ValueError as error:
            showWarning(str(error), parent=self)
            return
        self.remember()
        if index is not None:
            self.mark_removed(self.entries[index])
        self.entries = new
        self.refresh_gallery(len(new) - 1 if index is None else index)
        self.fetch_icons()

    def replace_selected(self):
        i = self.gallery.currentRow()
        if i >= 0:
            self.change(self.selected_photo(), i)

    def add_selected(self):
        self.change(self.selected_photo(), None)

    def delete_selected(self):
        i = self.gallery.currentRow()
        if i < 0:
            return
        if len(self.entries) == 1:
            showWarning('Keep at least one photograph so the identification card remains usable.', parent=self)
            return
        self.remember()
        self.mark_removed(self.entries.pop(i))
        self.refresh_gallery(i)
        self.fetch_icons()

    def move(self, delta):
        i = self.gallery.currentRow()
        j = i + delta
        if i < 0 or not 0 <= j < len(self.entries):
            return
        self.remember()
        self.entries[i], self.entries[j] = self.entries[j], self.entries[i]
        self.refresh_gallery(j)
        self.fetch_icons()

    def undo_edit(self):
        if self.history:
            self.entries, self.pending, self.unblocked, i = self.history.pop()
            self.refresh_gallery(i)
            self.fetch_icons()

    def recover_blacklisted(self):
        if self.busy or self.saving:
            return
        try:
            wanted = (rejected_ids(self.taxon) | self.pending) - self.unblocked
            if not wanted:
                tooltip('No blacklisted iNaturalist photos for this species.')
                return
            existing = entry_ids(';;'.join(self.entries))
            metadata = {**self.photo_metadata, **self.photos}
            size = self.selected_variant()
            dialog = RecoveryDialog(self, self.taxon, self.scientific, wanted,
                                    existing, metadata, size, self.cache_path)
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            action, identities = dialog.action, dialog.chosen
            photos = dict(dialog.photos)
            dialog.deleteLater()
            if not accepted or not identities:
                return
            new = list(self.entries)
            if action == 'restore':
                for identity in identities:
                    if identity in existing:
                        continue
                    entry = recovery.recover_entry(photos.get(identity), identity, size)
                    if not entry:
                        raise ValueError(f'Could not verify metadata for photo {identity}.')
                    new.append(entry)
                    existing.add(identity)
            self.remember()
            self.pending.difference_update(identities)
            self.unblocked.update(identities)
            self.entries = new
            index = len(new) - 1 if action == 'restore' else self.gallery.currentRow()
            self.refresh_gallery(index)
            self.fetch_icons()
        except Exception as error:
            showWarning(f'Could not recover photographs: {error}', parent=self)

    def has_changes(self):
        value = ';;'.join(self.entries)
        return bool(value != self.original or self.unblocked or
                    (self.pending - entry_ids(value)))

    def open_photo(self):
        photo = self.selected_photo()
        if photo:
            openLink(photo.get('original') or engine.photo_url(photo, 'original'))

    def save_edits(self):
        if self.busy or self.collection is not mw.col:
            return
        new = ';;'.join(self.entries)
        if not self.has_changes():
            return
        # Apply only the captured note and field; concurrent changes abort.
        self.busy = True
        self.saving = True
        self.update_buttons()
        self.cancel.setEnabled(False)
        self.status.setText('Saving gallery…')
        original = self.original
        note_id = self.note_id
        taxon = self.taxon
        pending = set(self.pending) - entry_ids(new)
        unblocked = set(self.unblocked)
        def op(col):
            note = col.get_note(note_id)
            if note['Images'] != original or engine.plain(note['iNaturalist ID']) != taxon:
                raise RuntimeError('The note changed while the editor was open. No changes saved.')
            note['Images'] = new
            return col.update_note(note)
        def success(_changes):
            try:
                update_rejections(taxon, added=pending, removed=unblocked)
            except Exception as error:
                showWarning(f'Gallery saved, but blacklist update failed: {error}', parent=self)
            self.saving = False
            self.accept()
            tooltip('Gallery saved. Use Anki Undo to reverse the note edit.')
        def failure(error):
            self.saving = False
            self.cancel.setEnabled(True)
            self.busy = False
            self.status.setText(str(error))
            self.update_buttons()
        CollectionOp(parent=self, op=op).success(success).failure(failure).run_in_background()


def refresh_preview(previewer, note_id, collection):
    if previewer is None or mw.col is not collection:
        return
    try:
        if getattr(previewer, '_open', False):
            card = previewer.card()
            if card is not None and card.nid == note_id:
                previewer._last_state = None
                previewer.render_card()
    except RuntimeError:
        # The preview window was closed while an operation was running.
        pass
    except Exception as error:
        showWarning(f'Photograph saved, but preview refresh failed: {error}', parent=mw)


def quick_replace(image_url, previewer, expected_note_id, collection):
    parent = previewer if previewer is not None else mw
    key = (id(collection), expected_note_id)
    if key in quick_replacements:
        tooltip('A photograph replacement is already in progress for this species.')
        return
    try:
        if collection is not mw.col:
            return
        note = current_note(previewer)
        if note is None or note.id != expected_note_id:
            raise RuntimeError('The displayed note changed. Right-click the photograph again.')
        original = note['Images']
        taxon = engine.plain(note['iNaturalist ID'])
        entries = core.split_gallery(original)
        index = core.gallery_index(entries, image_url)
        if index is None:
            raise RuntimeError('Could not identify a unique gallery photograph. Use Manage photographs.')
        config = mw.addonManager.getConfig(__name__) or {}
        cache_path = config.get('batch_cache_path', '')
        sizes = core.enabled_sizes(config.get('replacement_sizes'))
        size = core.replacement_size(entries, index, sizes)
        removed = entry_ids(entries[index])
    except Exception as error:
        showWarning(f'Species Photo Editor: {error}', parent=parent)
        return

    quick_replacements.add(key)
    tooltip('Finding the top-ranked research-grade alternative…')

    def fail(error):
        quick_replacements.discard(key)
        showWarning(f'Species Photo Editor: {error}', parent=mw)

    def candidate_ready(future):
        try:
            photo = future.result()
            if mw.col is not collection:
                quick_replacements.discard(key)
                return
            if photo is None:
                raise RuntimeError('No eligible alternative found. Your existing photograph was kept.')
            if photo['id'] in rejected_ids(taxon):
                raise RuntimeError('The candidate is now blacklisted. Try again.')
            new = ';;'.join(core.make_replacement(entries, index, photo, size))
        except Exception as error:
            fail(error)
            return

        def operation(col):
            if col is not collection:
                raise RuntimeError('The collection changed. No changes saved.')
            current = col.get_note(expected_note_id)
            if current['Images'] != original or engine.plain(current['iNaturalist ID']) != taxon:
                raise RuntimeError('The note changed while searching for a replacement. No changes saved.')
            if photo['id'] in rejected_ids(taxon):
                raise RuntimeError('The candidate is now blacklisted. No changes saved.')
            current['Images'] = new
            return col.update_note(current)

        def success(_changes):
            quick_replacements.discard(key)
            try:
                record_rejections(taxon, removed - entry_ids(new))
            except Exception as error:
                showWarning(f'Photograph replaced, but blacklist update failed: {error}', parent=mw)
            refresh_preview(previewer, expected_note_id, collection)
            tooltip('Photograph replaced. Use Anki Undo to reverse the note edit.')

        try:
            CollectionOp(parent=mw, op=operation).success(success).failure(fail).run_in_background()
        except Exception as error:
            fail(error)

    try:
        mw.taskman.run_in_background(
            lambda: core.top_ranked_candidate(taxon, entries, cache_path, filters.settings(config)),
            candidate_ready, uses_collection=False
        )
    except Exception as error:
        fail(error)


def open_editor(image_url=None, previewer=None, expected_note_id=None, collection=None):
    parent = previewer if previewer is not None else mw
    try:
        if collection is not None and collection is not mw.col:
            return
        note = current_note(previewer)
        if note is None:
            showWarning('Open a supported species card in Review or Browser Preview first.', parent=parent)
            return
        if expected_note_id is not None and note.id != expected_note_id:
            showWarning('The displayed note changed. Open the photo editor again.', parent=parent)
            return
        entries = core.split_gallery(note['Images'])
        selected = core.gallery_index(entries, image_url) if image_url else None
        selected = selected if selected is not None else 0
        dialog = PhotoDialog(note, selected, parent=parent)
        result = dialog.exec()
        edited_collection = dialog.collection
        dialog.deleteLater()
        if result == QDialog.DialogCode.Accepted:
            refresh_preview(previewer, note.id, edited_collection)
    except Exception as error:
        showWarning(f'Species Photo Editor: {error}', parent=parent)


def context_menu(webview, menu):
    try:
        previewer = previewer_for_webview(webview)
        if previewer is None and (mw.state != 'review' or webview is not mw.reviewer.web):
            return
        note = current_note(previewer)
        if note is None:
            return
        request = webview.lastContextMenuRequest() if hasattr(webview, 'lastContextMenuRequest') else None
        url = request.mediaUrl().toString() if request else ''
        identity = photo_id(url)
        collection = mw.col
        note_id = note.id
        if (identity and identity in entry_ids(note['Images'])) or (url and url in entry_sources(note['Images'])):
            menu.addAction('Replace photograph', lambda _checked=False: open_editor(url, previewer, note_id, collection))
            try:
                index = core.gallery_index(core.split_gallery(note['Images']), url)
            except ValueError:
                index = None
            if index is not None:
                action = menu.addAction('Replace with top-ranked photo',
                                        lambda _checked=False: quick_replace(url, previewer, note_id, collection))
                action.setEnabled((id(collection), note_id) not in quick_replacements)
        else:
            menu.addAction('Manage photographs…', lambda _checked=False: open_editor(previewer=previewer, expected_note_id=note_id, collection=collection))
    except Exception:
        # Do not interfere with the normal context menu.
        return


def previewer_did_init(previewer):
    global last_previewer
    last_previewer = ref(previewer)
    shortcut = QShortcut(QKeySequence('Ctrl+Alt+P'), previewer)
    shortcut.setContext(Qt.ShortcutContext.WindowShortcut)
    shortcut.activated.connect(lambda: open_editor(previewer=previewer))
    previewer._species_photo_editor_shortcut = shortcut


def tools_previewer():
    if current_note() is not None or last_previewer is None:
        return None
    previewer = last_previewer()
    try:
        if previewer is not None and getattr(previewer, '_open', False) and previewer.isVisible():
            return previewer
    except RuntimeError:
        pass
    return None


def reset_blacklist(parent):
    previewer = tools_previewer()
    note = current_note(previewer)
    if note is None:
        showWarning('Open a supported species card in Review or Browser Preview first.', parent=parent)
        return
    taxon = engine.plain(note['iNaturalist ID'])
    name = engine.plain(note['Scientific']) if 'Scientific' in note else taxon
    try:
        count = len(rejected_ids(taxon))
        if not count:
            tooltip('No rejected photographs for this taxon.')
        elif askUser(f'Clear {count} rejected photo IDs for {name} (iNaturalist {taxon})?', parent=parent):
            clear_rejections(taxon)
            tooltip('Rejection list cleared for this taxon.')
    except Exception as error:
        showWarning(f'Could not clear blacklist: {error}', parent=parent)


action = QAction('Manage photographs…', mw)
action.setShortcut(QKeySequence('Ctrl+Alt+P'))
action.triggered.connect(lambda _checked=False: open_editor(previewer=tools_previewer()))
editor_menu = QMenu('Species Photo Editor', mw.form.menuTools)
editor_menu.addAction(action)
def open_settings():
    dialog = SettingsDialog(mw, __name__, reset_blacklist)
    dialog.exec()
    dialog.deleteLater()

settings_action = editor_menu.addAction('Photo settings…')
settings_action.triggered.connect(lambda *_: open_settings())
mw.form.menuTools.addMenu(editor_menu)
gui_hooks.webview_will_show_context_menu.append(context_menu)

if hasattr(gui_hooks, "previewer_did_init"):
    gui_hooks.previewer_did_init.append(previewer_did_init)
