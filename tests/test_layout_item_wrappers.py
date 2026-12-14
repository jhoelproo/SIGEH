"""A widget moved between layouts must not leave PySide a freed layout item.

The leftover wrapper crashed ``MainWindow._fill_list`` at ``widget.clear()``
(shiboken6 ``BindingManager::releaseWrapper``) whenever a new list row was
allocated at the address of the freed item and ``clear()`` skipped that row.
"""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Runs apart because the failure ends the process. The debug allocator fills
# freed memory, so the stale wrapper fails every time instead of now and then.
CATALOG_REFILL = """
import sys
from types import SimpleNamespace
from PySide6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
    QSpinBox, QTabBar, QVBoxLayout, QWidget,
)
from shiboken6 import Shiboken
from catalog_workspace_design import CatalogWorkspace

application = QApplication([])
surface = QWidget()
catalog_layout = QVBoxLayout(surface)
search = QHBoxLayout()
search.addWidget(QLabel("Buscar"))
catalog_layout.addLayout(search)
catalog = QListWidget()
catalog_layout.addWidget(catalog)
# Same construction as MainWindow: the quantity and the keyboard button sit in
# a nested row, and CatalogWorkspace moves both elsewhere.
quantity = QSpinBox()
controls = QWidget()
QHBoxLayout(controls).addWidget(quantity)
row = QHBoxLayout()
row.addWidget(controls)
keyboard_add = QPushButton("Añadir")
row.addWidget(keyboard_add)
catalog_layout.addLayout(row)
moved = [row.itemAt(index) for index in range(2)]
freed = {Shiboken.getCppPointer(wrapper)[0] for wrapper in moved}
tabs = QTabBar()
tabs.addTab("Medicamentos")
workspace = CatalogWorkspace(
    SimpleNamespace(
        catalog_layout=catalog_layout, qty=quantity, tabs=tabs,
        btn_add=keyboard_add,
        source_lists={"Medicamentos": catalog},
        get_current_category=lambda: "Medicamentos",
    ),
    None,
)
assert row.count() == 0 and search.count() == 2
# Checked on the wrapper itself: whether a row lands on the freed address is up
# to the allocator, so the refill below cannot prove the fix on its own.
assert not any(map(Shiboken.isValid, moved)), "stale wrapper of the freed layout item"
for _ in range(20):
    items = [QListWidgetItem(str(index)) for index in range(2000)]
    # clear() deletes the first row while it walks the list, so it skips the
    # second one and leaves it to the C++ destructor: the path that crashed.
    items.sort(key=lambda item: Shiboken.getCppPointer(item)[0] not in freed)
    items.insert(0, items.pop())
    while items:
        catalog.addItem(items.pop(0))
    catalog.clear()
"""


def test_catalog_refill_survives_after_the_quantity_changes_layout():
    result = subprocess.run(
        [sys.executable, "-c", CATALOG_REFILL],
        cwd=ROOT,
        env={
            **os.environ,
            "QT_QPA_PLATFORM": "offscreen",
            "PYTHONMALLOC": "debug",
            "PYTHONPATH": str(ROOT),
        },
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, result.stderr[-2000:]
