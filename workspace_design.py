"""Shared visual components for the billing workspaces."""

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import (
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from sigeh_visual_theme import visual_theme_tokens
from workspace_accents import MetricCard


def release_from_layout(widget):
    """Take ``widget`` out of its layout before another layout adopts it.

    PySide wraps every item of a layout passed to ``addLayout`` and drops that
    wrapper only in ``removeWidget``. If Qt moves the widget by itself, the
    wrapper keeps the address of the freed item; a list row created at that
    address then crashes the process in ``QListWidget.clear()``.
    """
    parent = widget.parentWidget()
    for layout in parent.findChildren(QLayout) if parent is not None else ():
        if layout.indexOf(widget) >= 0:
            layout.removeWidget(widget)
            return


def workspace_styles(dark):
    """Workspace rules drawn only from the shared token authority."""
    t = visual_theme_tokens(bool(dark))
    background, panel, text, muted = (
        t["content_bg"], t["panel_bg"], t["text_primary"], t["text_muted"]
    )
    quiet = t["border_subtle"]
    return f"""
    QWidget {{ font-family: 'Segoe UI'; font-size: 9pt; }}
    QLabel, QGroupBox, QPushButton, QLineEdit, QComboBox, QToolButton,
    QTabBar, QTableWidget, QListWidget {{ font-family: 'Segoe UI'; }}
    QLineEdit, QComboBox {{ min-height: 22px; padding: 3px 7px; }}
    QLineEdit#ModernSearch {{ min-height: 22px; padding: 3px 7px; }}
    QWidget#DesignSurface {{ background: {background}; color: {text}; }}
    QWidget#DesignCard, QWidget#DesignDetail {{ background: {panel};
        border: 1px solid {quiet}; border-radius: 10px; }}
    QLabel#DesignTitle {{ color: {text}; font-size: 13pt; font-weight: 800;
        border: none; background: transparent; padding: 2px 4px; }}
    QLabel#DesignCaption {{ color: {muted}; border: none; background: transparent; }}
    QLabel#DesignValue {{ color: {text}; border: none; background: transparent;
        font-weight: 700; padding: 4px 0; }}
    QLabel#DesignTotal {{ color: {t["total_text"]}; background: {t["total_bg"]};
        border-radius: 8px; border: 1px solid {t["total_border"]}; padding: 12px;
        font-size: 18pt; font-weight: 800; }}
    QPushButton#DesignPill {{ background: {panel}; color: {text}; border: 1px solid {quiet};
        border-radius: 8px; padding: 7px 10px; font-weight: 700; }}
    QPushButton#DesignPill:checked {{ background: {t["selection_bg"]};
        color: {t["selection_text"]}; border-color: {t["border_focus"]}; }}
    QPushButton#DesignAdd {{ background: {t["button_primary_bg"]};
        color: {t["button_primary_text"]}; padding: 5px 10px;
        border: 1px solid {t["button_primary_bg"]}; border-radius: 6px; font-weight: 700; }}
    QPushButton#DesignAdd:hover {{ background: {t["button_primary_hover"]}; }}
    QWidget#DesignCatalogRow {{ background: {panel}; border-bottom: 1px solid {quiet}; }}
    QWidget#DesignCatalogRow[selected="true"] {{ background: {t["selection_bg"]};
        color: {t["selection_text"]}; }}
    QWidget#DesignCatalogRow QLabel {{ background: transparent; border: none; color: {text}; }}
    QWidget#DesignCatalogRow[selected="true"] QLabel {{ color: {t["selection_text"]}; }}
    QToolButton#DesignStar {{ color: {t["warning"]}; border: none; background: transparent;
        font-size: 18pt; }}
    QGroupBox#DesignPatient {{ background: {panel}; border: 1px solid {quiet};
        border-radius: 10px; padding: 12px; margin-top: 15px; font-weight: 700; }}
    QGroupBox#DesignPatient::title {{ color: {text}; padding: 0 8px; }}
    QWidget#HeaderWidget {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:0,
        stop:0 {t["header_bg"]},stop:1 {t["header_bg_end"]}); color: {t["header_text"]};
        border-bottom: 1px solid {t["header_border"]}; }}
    QWidget#NavWidget {{ background: {t["sidebar_bg"]}; border-right: 1px solid {quiet}; }}
    QLabel#BillingEditMode {{ color: {t["danger_text"]}; font-weight: 700;
        font-size: 11pt; border: none; background: transparent; }}
    QWidget#NavWidget QPushButton {{ text-align: left; padding: 9px; border-radius: 7px; }}
    QWidget#DesignDetail QScrollArea, QWidget#DesignDetail QWidget#DetailContents {{
        background: {panel}; border: none; }}
    QTableWidget {{ gridline-color: {quiet}; selection-background-color: {t["selection_bg"]};
        selection-color: {t["selection_text"]}; }}
    QTableWidget::item {{ padding: 5px; }}
    QHeaderView::section {{ background: {t["table_header_bg"]}; color: {text};
        padding: 8px 5px; border: none; border-right: 1px solid {quiet};
        border-bottom: 1px solid {quiet}; font-weight: 700; }}
    """


WORKSPACE_MARKER = "/* sigeh-workspace-styles */"


def replace_workspace_styles(widget, dark):
    """Swap the workspace block of ``widget``'s sheet; never stack copies."""
    base = widget.styleSheet().split(WORKSPACE_MARKER, 1)[0]
    widget.setStyleSheet(base + WORKSPACE_MARKER + workspace_styles(dark))


def title(text):
    label = QLabel(text)
    label.setTextFormat(Qt.PlainText)
    label.setObjectName("DesignTitle")
    label.setWordWrap(True)
    return label


def metric_row(labels, tones=()):
    container = QWidget()
    layout = QHBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    for index, label in enumerate(labels):
        card = MetricCard(label, tones[index] if index < len(tones) else "blue")
        layout.addWidget(card, 1)
    return container


def pill(text, callback, parent=None):
    button = QPushButton(text, parent)
    button.setObjectName("DesignPill")
    button.setCheckable(True)
    button.setAutoDefault(False)
    button.clicked.connect(callback)
    return button


class DetailPanel(QWidget):
    def __init__(self, heading, fields, actions=(), parent=None):
        super().__init__(parent)
        self.setObjectName("DesignDetail")
        self.setMinimumWidth(210)
        self.setMaximumWidth(290)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        contents = QWidget()
        contents.setObjectName("DetailContents")
        scroll.setWidget(contents)
        layout = QVBoxLayout(contents)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.addWidget(title(heading))
        self.patient = QLabel("Selecciona una fila")
        self.patient.setObjectName("DesignValue")
        self.patient.setTextFormat(Qt.PlainText)
        self.patient.setWordWrap(True)
        layout.addWidget(self.patient)
        self.fields = {}
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.WrapAllRows)
        for key, label in fields:
            value = QLabel("—")
            value.setTextFormat(Qt.PlainText)
            value.setWordWrap(True)
            value.setObjectName("DesignValue")
            self.fields[key] = value
            form.addRow(label, value)
        layout.addLayout(form)
        self.buttons = {}
        buttons = QGridLayout()
        for index, (key, label, callback) in enumerate(actions):
            button = QPushButton(label)
            button.setAutoDefault(False)
            button.setMinimumWidth(0)
            button.clicked.connect(callback)
            self.buttons[key] = button
            buttons.addWidget(button, index, 0)
        layout.addLayout(buttons)
        layout.addStretch(1)

    def show_values(self, patient, values):
        self.patient.setText(str(patient or "Selecciona una fila"))
        for key, label in self.fields.items():
            label.setText(str(values.get(key) or "—"))


def fit_detail_panel(panel, width, minimum=1250):
    """Show the panel on wide surfaces unless the user chose otherwise."""
    forced = panel.property("forced")
    panel.setVisible(bool(forced) if forced is not None else width >= minimum)


class DetailResponsive(QObject):
    def __init__(self, surface, panel, minimum=1250):
        super().__init__(surface)
        self.panel = panel
        self.minimum = minimum
        self.surface = surface
        self.fitted = None
        surface.installEventFilter(self)
        fit_detail_panel(panel, surface.width(), minimum)

    def refit(self):
        fit_detail_panel(self.panel, self.surface.width(), self.minimum)
        if self.fitted is not None:
            self.fitted(not self.panel.isHidden())

    def eventFilter(self, watched, event):
        if event.type() == QEvent.Resize:
            self.refit()
        return False
