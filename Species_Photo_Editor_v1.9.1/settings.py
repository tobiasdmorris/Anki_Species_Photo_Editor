from aqt import mw
from aqt.qt import (QCheckBox, QDialog, QDialogButtonBox, QGroupBox,
                    QHBoxLayout, QLabel, QPushButton, QVBoxLayout)
from aqt.utils import showWarning
from . import core, filters


class SettingsDialog(QDialog):
    def __init__(self, parent, package, clear_blacklist):
        super().__init__(parent)
        self.package = package
        self.setWindowTitle('Photo settings')
        config = mw.addonManager.getConfig(package) or {}
        layout = QVBoxLayout(self)
        sizes = QGroupBox('Replacement display resolutions')
        layout.addWidget(sizes)
        row = QHBoxLayout(sizes)
        enabled = core.enabled_sizes(config.get('replacement_sizes'))
        self.sizes = {}
        for size in core.DISPLAY_SIZES:
            box = QCheckBox(size.title())
            box.setChecked(size in enabled)
            self.sizes[size] = box
            row.addWidget(box)
        layout.addWidget(QLabel('Include photos with the following annotations'))
        columns = QHBoxLayout()
        layout.addLayout(columns)
        blocked = filters.settings(config)
        self.values = {}
        for title, group in filters.GROUPS.items():
            panel = QGroupBox(title)
            panel.setMinimumWidth(panel.fontMetrics().horizontalAdvance(title) + 56)
            columns.addWidget(panel, 1)
            column = QVBoxLayout(panel)
            options = dict(group)
            options[filters.MISSING[title]] = 'Unspecified'
            for value, label in options.items():
                box = QCheckBox(label)
                box.setChecked(value not in blocked)
                self.values[value] = box
                column.addWidget(box)
            column.addStretch()
        layout.addWidget(QLabel('Unspecified includes records without that annotation.'))
        actions = QHBoxLayout()
        layout.addLayout(actions)
        clear = QPushButton('Clear current species’ photo blacklist…')
        clear.clicked.connect(lambda: clear_blacklist(self))
        actions.addWidget(clear)
        actions.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save |
                                   QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.save)
        buttons.rejected.connect(self.reject)
        actions.addWidget(buttons)
        self.resize(max(640, self.sizeHint().width() + 32), self.sizeHint().height())

    def save(self):
        sizes = [k for k, box in self.sizes.items() if box.isChecked()]
        included = [k for k, box in self.values.items() if box.isChecked()]
        if not sizes:
            showWarning('Select at least one display resolution.', parent=self)
            return
        for title, group in filters.GROUPS.items():
            if not set(included).intersection([*group, filters.MISSING[title]]):
                showWarning(f'Select at least one option in {title}.', parent=self)
                return
        try:
            config = mw.addonManager.getConfig(self.package) or {}
            config.update(replacement_sizes=sizes, included_values=included)
            for key in ('filter_life','filter_alive','filter_evidence','excluded_values'):
                config.pop(key, None)
            mw.addonManager.writeConfig(self.package, config)
        except Exception as error:
            showWarning(str(error), parent=self)
            return
        self.accept()
