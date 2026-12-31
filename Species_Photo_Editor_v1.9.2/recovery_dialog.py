"""Per-species recovery dialog. All recovered metadata and previews are in memory."""
from functools import partial

from aqt import mw
from aqt.qt import (QAbstractItemView, QDialog, QHBoxLayout, QIcon, QLabel,
                    QListWidget, QListWidgetItem, QPoint, QPushButton, QPixmap,
                    QSize, Qt, QTimer, QVBoxLayout)
from aqt.utils import openLink

from . import core, engine, recovery

ROLE = Qt.ItemDataRole.UserRole
ROW_HEIGHT = 92


class RecoveryDialog(QDialog):
    def __init__(self, parent, taxon, scientific, identities, existing, metadata, size, cache_path):
        super().__init__(parent)
        self.setWindowTitle('Recover blacklisted images')
        self.resize(780, 610)
        self.taxon = str(taxon)
        self.identities = sorted(identities, key=lambda identity: (
            not (identity.isascii() and identity.isdigit()),
            -int(identity) if identity.isascii() and identity.isdigit() else identity))
        self.existing = set(existing)
        self.size = size
        self.cache_path = cache_path
        self.photos = {}
        for identity in self.identities:
            photo = recovery.recovery_photo(metadata.get(identity), {identity})
            if photo:
                self.photos[identity] = photo
        self.cursor = recovery.Cursor()
        self.scanned = 0
        self.searching = False
        self.closed = False
        self.icons = {}
        self.loading_icon = False
        self.action = ''
        self.chosen = []
        self.status_text = ''

        root = QVBoxLayout(self)
        title = QLabel(f'{scientific} — {len(self.identities)} blacklisted photos')
        title.setTextFormat(Qt.TextFormat.PlainText)
        root.addWidget(title)
        instructions = QLabel(
            'Select photos to restore to the end of the current gallery at '
            f'{size.title()} resolution. Use Ctrl or Shift to select several.')
        instructions.setWordWrap(True)
        root.addWidget(instructions)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setUniformItemSizes(True)
        self.list.setIconSize(QSize(120, 78))
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerItem)
        root.addWidget(self.list, 1)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        root.addWidget(self.status)
        controls = QHBoxLayout()
        root.addLayout(controls)
        self.restore = QPushButton('Restore selected')
        self.restore.clicked.connect(lambda: self.choose('restore'))
        controls.addWidget(self.restore)
        self.unblock = QPushButton('Remove from blacklist only')
        self.unblock.clicked.connect(lambda: self.choose('unblock'))
        controls.addWidget(self.unblock)
        self.search = QPushButton('Search more')
        self.search.clicked.connect(self.search_more)
        controls.addWidget(self.search)
        controls.addStretch()
        cancel = QPushButton('Cancel')
        cancel.clicked.connect(self.reject)
        controls.addWidget(cancel)

        self.list.itemSelectionChanged.connect(self.update_buttons)
        self.list.itemDoubleClicked.connect(self.open_photo)
        self.list.verticalScrollBar().valueChanged.connect(self.queue_thumbnail)
        self.finished.connect(self.on_finished)
        self.fill()
        QTimer.singleShot(0, self.start_search)

    def on_finished(self, *_):
        self.closed = True

    def missing(self):
        return set(self.identities) - self.photos.keys() - self.existing

    def selected(self):
        return [item.data(ROLE) for item in self.list.selectedItems()]

    def fill(self):
        selected = set(self.selected())
        scroll = self.list.verticalScrollBar().value()
        self.list.blockSignals(True)
        self.list.clear()
        for identity in self.identities:
            photo = self.photos.get(identity)
            if photo:
                entry = recovery.recover_entry(photo, identity, self.size)
                credit = engine.plain(core.entry_credit(entry or '')) or core.contributor_label(photo)
                detail = f'{self.size.title()} · {core.resolution_label(core.variant_area(photo, self.size))}'
            else:
                credit = f'iNaturalist photo {identity}'
                detail = 'Metadata not yet found'
            if identity in self.existing:
                detail = 'Already in gallery — restore to unblacklist'
            item = QListWidgetItem(f'{credit}\n{detail}\nPhoto ID: {identity}')
            item.setData(ROLE, identity)
            item.setSizeHint(QSize(0, ROW_HEIGHT))
            if identity in self.icons:
                item.setIcon(self.icons[identity])
            self.list.addItem(item)
            item.setSelected(identity in selected)
        self.list.verticalScrollBar().setValue(scroll)
        self.list.blockSignals(False)
        self.update_buttons()
        self.queue_thumbnail()

    def update_buttons(self, *_):
        selected = self.selected()
        self.restore.setEnabled(bool(selected) and all(
            identity in self.existing or identity in self.photos for identity in selected))
        self.unblock.setEnabled(bool(selected))
        missing = len(self.missing())
        self.search.setEnabled(bool(missing) and not self.searching and not self.cursor.exhausted)
        self.search.setText('Searching…' if self.searching else 'Search more')
        summary = f'{len(self.identities) - missing}/{len(self.identities)} photos ready to restore.'
        if missing:
            summary += f' {missing} not found; {self.scanned:,} observations searched.'
            if self.cursor.exhausted:
                summary += ' Search exhausted. Unavailable photos can still be unblacklisted.'
        if self.status_text:
            summary += '\n' + self.status_text
        self.status.setText(summary)

    def start_search(self):
        if not self.closed and self.missing():
            self.search_more()

    def search_more(self):
        if self.closed or self.searching or self.cursor.exhausted or not self.missing():
            return
        ids, cursor = set(self.missing()), self.cursor
        self.searching = True
        self.status_text = 'Looking up exact photo IDs in iNaturalist observations and curated photographs…'
        self.update_buttons()

        def done(future):
            if self.closed:
                return
            self.searching = False
            try:
                result = future.result()
                self.photos.update(result.photos)
                self.cursor = result.cursor
                self.scanned += result.scanned
                self.status_text = result.error
            except Exception as error:
                self.status_text = str(error)
            self.fill()

        mw.taskman.run_in_background(
            partial(recovery.search_batch, self.taxon, ids, cursor, self.cache_path),
            done, uses_collection=False)

    def queue_thumbnail(self, *_):
        if not self.closed:
            QTimer.singleShot(0, self.load_visible_thumbnail)

    def load_visible_thumbnail(self):
        if self.closed or self.loading_icon:
            return
        first = self.list.indexAt(QPoint(1, 1)).row()
        if first < 0:
            first = self.list.verticalScrollBar().value()
        count = max(1, self.list.viewport().height() // ROW_HEIGHT + 2)
        for row in range(first, min(first + count, self.list.count())):
            identity = self.list.item(row).data(ROLE)
            if identity in self.icons or identity not in self.photos:
                continue
            self.loading_icon = True

            def done(future, identity=identity):
                if self.closed:
                    return
                self.loading_icon = False
                pixmap = QPixmap()
                try:
                    data = future.result()
                    if data:
                        pixmap.loadFromData(data)
                except Exception:
                    pass
                icon = QIcon(pixmap)
                self.icons[identity] = icon
                for index in range(self.list.count()):
                    item = self.list.item(index)
                    if item.data(ROLE) == identity:
                        item.setIcon(icon)
                        break
                self.queue_thumbnail()

            mw.taskman.run_in_background(partial(core.candidate_thumbnail, self.photos[identity]),
                                          done, uses_collection=False)
            break

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, 'list'):
            self.queue_thumbnail()

    def open_photo(self, item):
        identity = item.data(ROLE)
        photo = self.photos.get(identity)
        if photo:
            openLink(engine.photo_url(photo, 'original'))
        elif identity.isascii() and identity.isdigit():
            openLink(f'https://www.inaturalist.org/photos/{identity}')

    def choose(self, action):
        chosen = self.selected()
        if not chosen:
            return
        if action == 'restore' and not all(
                identity in self.existing or identity in self.photos for identity in chosen):
            return
        self.action = action
        self.chosen = chosen
        self.accept()
