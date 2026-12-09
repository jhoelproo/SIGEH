"""A Tk-compat event filter cleared by the garbage collector lets events pass."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication, QWidget

from ADMISION_PYSIDE6_V15.qt_compat import _EventFilter


def test_cleared_filter_does_not_raise():
    QApplication.instance() or QApplication([])
    owner = QWidget()
    try:
        event_filter = _EventFilter(owner)
        del event_filter.owner
        assert event_filter.eventFilter(owner, QEvent(QEvent.StyleChange)) is False
    finally:
        owner.deleteLater()
