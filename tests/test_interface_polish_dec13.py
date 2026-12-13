"""Visual defects fixed on 2026-12-13: rejected stylesheets and control arrows."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from pathlib import Path

import pytest
from PySide6.QtCore import qInstallMessageHandler
from PySide6.QtWidgets import QApplication, QComboBox

from ADMISION_PYSIDE6_V15 import qt_compat
from billing_items_design import receipt_table_styles
from CALCULOS_QT import get_stylesheet
from control_arrows import control_arrow_styles


@pytest.fixture
def parse_warnings():
    QApplication.instance() or QApplication([])
    messages = []
    previous = qInstallMessageHandler(lambda _kind, _context, text: messages.append(text))
    try:
        yield messages
    finally:
        qInstallMessageHandler(previous)


def test_compat_button_stylesheet_is_accepted_by_qt(parse_warnings):
    button = qt_compat.Button(None, text="Abrir hoja", bootstyle="success")
    sheet = button.styleSheet()
    button.ensurePolished()
    assert sheet.startswith("QPushButton{")
    assert "QPushButton:hover{" in sheet
    assert not [text for text in parse_warnings if "Could not parse" in text]


def test_compat_entry_stylesheet_is_accepted_by_qt(parse_warnings):
    entry = qt_compat.Entry(
        None, background="#FFFFFF", hoverbackground="#F7FAFD", focus_border="#1769AA"
    )
    entry.ensurePolished()
    assert entry.styleSheet().startswith("QLineEdit{")
    assert not [text for text in parse_warnings if "Could not parse" in text]


def test_compat_menubutton_keeps_its_own_text_color(parse_warnings):
    button = qt_compat.Menubutton(None, text="Todos", bg="#FFFFFF", fg="#1F2A37")
    assert " color: #1F2A37;" in button.styleSheet()


@pytest.mark.parametrize("dark", [False, True])
def test_dropdowns_and_spin_boxes_use_theme_arrows(parse_warnings, dark):
    sheet = get_stylesheet(dark)
    assert "QComboBox::drop-down" in sheet
    assert "QSpinBox::up-arrow" in sheet
    combo = QComboBox()
    combo.setStyleSheet(sheet)
    combo.ensurePolished()
    assert not [text for text in parse_warnings if "Could not parse" in text]


def test_arrow_images_exist_and_paths_are_quoted():
    sheet = control_arrow_styles("#405267", "#7C8B9A")
    paths = [part.split('"')[0] for part in sheet.split('url("')[1:]]
    assert len(set(paths)) == 4
    assert all(Path(path).is_file() and "\\" not in path for path in paths)


@pytest.mark.parametrize("dark", [False, True])
def test_empty_receipt_row_header_follows_the_panel(dark):
    assert "QHeaderView {" in receipt_table_styles(dark)
